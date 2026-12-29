# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Tests for the analysis, sessions and export features. All data is invented."""
from __future__ import annotations

import csv
import io
import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import cost_estimation, insights  # noqa: E402
from backend import insights_api  # noqa: E402


def row(day="2026-03-10", cost=1.0, session="s1", **kw):
    base = {"ts": f"{day}T10:00:00+01:00" if day else "", "day": day, "source": "claude", "project": "demo",
            "branch": "", "subagent": False, "sessionId": session, "model": "claude-opus-4", "input": 100,
            "output": 10, "cacheRead": 0, "cacheWrite": 0, "cacheWriteLong": 0, "cost": cost,
            "priced": True, "measured": True}
    assert set(kw) <= set(base)
    return {**base, **kw}


# ── Forecast and budget ───────────────────────────────────────────


def test_forecast_ignores_other_months_and_future_days():
    rows = [row("2026-02-28", 99), row("2026-03-01", 4), row("2026-03-10", 6), row("2026-03-11", 50), row("", 7)]
    f = insights.forecast(rows, date(2026, 3, 10))
    assert (f["spentUSD"], f["dailyAverageUSD"], f["forecastUSD"]) == (10, 1, 31)
    assert f["reliable"] is True


@pytest.mark.parametrize("today,days", [
    (date(2026, 2, 10), 28), (date(2028, 2, 10), 29), (date(2026, 4, 10), 30), (date(2026, 12, 10), 31)])
def test_forecast_month_lengths(today, days):
    f = insights.forecast([row(today.isoformat(), 10)], today)
    assert f["daysInMonth"] == days
    assert f["forecastUSD"] == days


def test_forecast_on_the_first_day_is_flagged():
    f = insights.forecast([row("2026-02-28", 50), row("2026-03-01", 2)], date(2026, 3, 1))
    assert f["spentUSD"] == 2 and f["forecastUSD"] == 62
    assert f["reliable"] is False


def test_forecast_without_data():
    f = insights.forecast([], date(2026, 3, 1))
    assert f["spentUSD"] == f["forecastUSD"] == 0


def test_forecast_on_the_last_day_is_what_was_spent():
    f = insights.forecast([row("2026-03-02", 12.5)], date(2026, 3, 31))
    assert f["forecastUSD"] == pytest.approx(12.5, abs=1e-5)


@pytest.mark.parametrize("budget,status,when", [
    (0, "none", None),
    (31, "on_track", None),              # forecast is exactly 31
    (20, "will_exceed", "2026-03-21"),   # 1 a day: 20 on the 20th, passed on the 21st
    (10, "will_exceed", "2026-03-11"),   # reached, not passed yet
    (5, "exceeded", "2026-03-10"),       # 4 on the 1st + 6 on the 10th
    (3, "exceeded", "2026-03-01"),
    (30.999999, "will_exceed", "2026-03-31"),
])
def test_budget_status(budget, status, when):
    rows = [row("2026-03-01", 4), row("2026-03-10", 6)]
    b = insights.budget_status(rows, date(2026, 3, 10), budget)
    assert (b["status"], b["date"]) == (status, when)


def test_budget_with_tiny_amounts_does_not_divide_by_zero():
    b = insights.budget_status([row("2026-03-10", 4e-6)], date(2026, 3, 10), 1e-5)
    assert b["status"] == "will_exceed"


def test_budget_on_the_last_day():
    b = insights.budget_status([row("2026-03-31", 10)], date(2026, 3, 31), 10)
    assert b["status"] == "on_track"


def test_subscription_is_a_multiple_of_the_fee():
    rows = [row("2026-03-10", 50)]
    assert insights.subscription_status(rows, date(2026, 3, 10), 0) is None
    s = insights.subscription_status(rows, date(2026, 3, 10), 20)
    assert s["multiple"] == 2.5 and s["forecastMultiple"] == 7.75


# ── Comparison ────────────────────────────────────────────────────


@pytest.mark.parametrize("period,today,current,previous", [
    ("today", date(2026, 3, 1), ("2026-03-01", "2026-03-01"), ("2026-02-28", "2026-02-28")),
    ("7d", date(2026, 3, 3), ("2026-02-25", "2026-03-03"), ("2026-02-18", "2026-02-24")),
    ("30d", date(2026, 1, 15), ("2025-12-17", "2026-01-15"), ("2025-11-17", "2025-12-16")),
    ("month", date(2026, 3, 1), ("2026-03-01", "2026-03-01"), ("2026-02-01", "2026-02-01")),
    ("month", date(2026, 1, 20), ("2026-01-01", "2026-01-20"), ("2025-12-01", "2025-12-20")),
    ("month", date(2026, 3, 31), ("2026-03-01", "2026-03-31"), ("2026-02-01", "2026-02-28")),
])
def test_period_ranges(period, today, current, previous):
    got = insights.period_ranges(period, today)
    assert [tuple(d.isoformat() for d in r) for r in got] == [current, previous]


def test_compare_values_and_movers():
    today = date(2026, 3, 10)
    rows = [row("2026-03-10", 6, "a", model="m1"), row("2026-03-10", 2, "b", model="m2", project="web"),
            row("2026-03-09", 2, "c", model="m1"), row("2026-03-09", 5, "c", model="m2"),
            row("2026-03-08", 500, "old")]
    c = insights.compare(rows, "today", today)
    assert c["cost"] == {"current": 8, "previous": 7, "delta": 1, "pct": pytest.approx(1 / 7, abs=1e-6)}
    assert (c["sessions"]["current"], c["sessions"]["previous"]) == (2, 1)
    assert (c["costPerSession"]["current"], c["costPerSession"]["previous"]) == (4, 7)
    assert [i["name"] for i in c["models"]["up"]] == ["m1"]
    assert [i["name"] for i in c["models"]["down"]] == ["m2"]
    assert c["projects"]["up"][0] == {"name": "web", "current": 2, "previous": 0, "delta": 2, "pct": None}
    # Movers explain the whole change when there are few of them.
    assert sum(i["delta"] for side in c["models"].values() for i in side) == pytest.approx(c["cost"]["delta"])


def test_compare_never_divides_by_zero():
    empty = insights.compare([], "7d", date(2026, 3, 10))
    assert empty["cost"] == {"current": 0, "previous": 0, "delta": 0, "pct": None}
    assert empty["costPerSession"]["current"] is None
    only_now = insights.compare([row("2026-03-10")], "7d", date(2026, 3, 10))
    assert only_now["cost"]["pct"] is None
    assert only_now["costPerSession"]["delta"] is None


# ── Sessions ──────────────────────────────────────────────────────


def make_sessions():
    rows = []
    for n in range(7):
        rows.append(row(f"2026-03-0{n + 1}", 1.0, f"s{n}", input=1000 * n))
    rows.append(row("2026-03-08", 4.0, "s0", model="m2", subagent=True))
    return rows


def test_sessions_sorting_and_pages():
    rows = make_sessions()
    first = insights.list_sessions(rows, rows, "cost", True, 1, 3)
    assert (first["total"], first["pages"], len(first["sessions"])) == (7, 3, 3)
    top = first["sessions"][0]
    assert (top["id"], top["cost"], top["subagentCost"], top["models"]) == ("s0", 5, 4, ["m2", "claude-opus-4"])
    ids = [s["id"] for p in (1, 2, 3) for s in insights.list_sessions(rows, rows, "cost", True, p, 3)["sessions"]]
    assert sorted(ids) == [f"s{n}" for n in range(7)]
    assert insights.list_sessions(rows, rows, "tokens")["sessions"][0]["id"] == "s6"
    assert insights.list_sessions(rows, rows, "date")["sessions"][0]["id"] == "s0"
    assert insights.list_sessions(rows, rows, "date", False)["sessions"][0]["id"] == "s1"
    assert insights.list_sessions(rows, rows, page=99, page_size=3)["page"] == 3
    assert insights.list_sessions([], [])["sessions"] == []


def test_same_id_in_two_sources_is_two_sessions():
    rows = [row(session="x"), row(session="x", source="codex")]
    assert insights.list_sessions(rows, rows)["total"] == 2


@pytest.mark.parametrize("costs,marked", [
    ([1, 1, 1, 1, 6], True),        # average 2, over twice
    ([3, 3, 3, 3, 8], False),       # average 4: exactly twice is not over
    ([1, 1, 1, 6], False),          # too few sessions
    ([.1, .1, .1, .1, .9], False),  # too cheap to matter
    ([0, 0, 0, 0, 0], False),
])
def test_expensive_threshold(costs, marked):
    rows = [row(cost=c, session=f"s{n}") for n, c in enumerate(costs)]
    rows += [row(cost=100, session="other", project="web")]
    assert (("claude", f"s{len(costs) - 1}") in insights.expensive_sessions(rows)) is marked


def test_session_detail():
    rows = make_sessions()
    d = insights.session_detail(rows, "claude", "s0")
    assert [m["model"] for m in d["models"]] == ["m2", "claude-opus-4"]
    assert [x["day"] for x in d["days"]] == ["2026-03-01", "2026-03-08"]
    assert sum(m["cost"] for m in d["models"]) == sum(x["cost"] for x in d["days"]) == d["cost"] == 5
    assert d["subagents"]["subagents"]["cost"] == 4
    assert d["expensive"]["times"] == 3.2
    assert insights.session_detail(rows, "codex", "s0") is None
    assert insights.session_detail(rows, "claude", "nope") is None


def test_session_identified_by_its_file_does_not_reveal_the_path():
    rows = [row(session="/Users/someone/logs/a.jsonl"), row(session="/Users/other/logs/a.jsonl", cost=2)]
    listed = insights.list_sessions(rows, rows, "cost")["sessions"]
    assert "/" not in json.dumps([s["id"] for s in listed])
    assert listed[0]["id"] != listed[1]["id"]
    assert insights.session_detail(rows, "claude", listed[0]["id"])["cost"] == 2


# ── Branches, subagents, cache ────────────────────────────────────


def test_branches_are_split_by_event():
    rows = [row(cost=3, branch="main"), row(cost=2, branch="feature/x"), row(cost=1), row(cost=4, branch="HEAD"),
            row(cost=50, branch="main", project="web")]
    b = insights.branches(rows, "demo")
    assert [(x["branch"], x["cost"], x["share"]) for x in b["branches"]] == [("main", 3, .3), ("feature/x", 2, .2)]
    assert b["noBranch"]["cost"] == 5
    assert b["total"]["cost"] == 10 == sum(x["cost"] for x in b["branches"]) + b["noBranch"]["cost"]


def test_branches_default_project_and_remainder():
    n = insights.MAX_BRANCHES + 3
    rows = [row(cost=n - i, branch=f"b{i:02}") for i in range(n)] + [row(cost=9999, project="plain")]
    b = insights.branches(rows)
    assert b["project"] == "demo" and b["projects"] == ["plain", "demo"]
    assert len(b["branches"]) == insights.MAX_BRANCHES and b["others"]["count"] == 3
    assert sum(x["cost"] for x in b["branches"]) + b["others"]["cost"] == b["total"]["cost"]
    assert insights.branches([])["project"] is None
    assert insights.branches([row()], "missing")["branches"] == []


def test_subagents_add_up():
    s = insights.subagents([row(cost=3), row(cost=1, subagent=True)])
    assert (s["main"]["cost"], s["subagents"]["cost"], s["subagents"]["share"]) == (3, 1, .25)
    assert insights.subagents([])["main"]["share"] is None


def test_cache_rate_cost_and_notices(monkeypatch):
    calls = []

    def fake_cost(model, *, cache_write=0, cache_write_long=0, when=None, channel=None, **kw):
        calls.append((model, when, channel))
        return cache_write * 1e-6 + cache_write_long * 2e-6
    monkeypatch.setattr(insights.pricing_mod, "event_cost", fake_cost)
    rows = [
        row(model="good", input=100, cacheRead=800, cacheWrite=60, cacheWriteLong=40),
        row(model="low", input=900_000, cacheRead=200_000),
        row(model="unused", input=0, cacheRead=10, cacheWrite=200_000, source="copilot-cli"),
        row(model="silent", input=5_000_000),
        row(model="guess", input=5_000_000, measured=False),
    ]
    got = {i["model"]: i for i in insights.cache_efficiency(rows)["models"]}
    assert got["good"]["hitRate"] == .8 and got["good"]["notices"] == []
    assert got["good"]["writeCostUSD"] == pytest.approx(140e-6)
    assert got["low"]["notices"] == ["low_hit_rate"]
    assert got["unused"]["notices"] == ["written_more_than_read"]
    assert got["silent"]["notices"] == []  # the provider may not report cache
    assert "guess" not in got
    assert sorted(calls) == [("good", date(2026, 3, 10), None), ("unused", date(2026, 3, 10), "copilot")]


# ── Analysis view ─────────────────────────────────────────────────


def test_analysis_filters_but_budget_covers_everything():
    today = date(2026, 3, 10)
    rows = [row(cost=10), row(cost=30, project="web", source="codex")]
    cfg = {"monthlyBudgetUSD": 25, "subscriptionMonthlyUSD": 20}
    a = insights.analysis(rows, cfg, today, "month", project="demo")
    assert a["forecast"]["spentUSD"] == a["comparison"]["cost"]["current"] == 10
    assert a["branches"]["total"]["cost"] == 10
    assert a["budget"]["status"] == "exceeded" and a["budget"]["spentUSD"] == 40
    assert a["subscription"]["multiple"] == 2
    assert insights.analysis(rows, {}, today, source="codex")["forecast"]["spentUSD"] == 30


# ── Ranges ────────────────────────────────────────────────────────


@pytest.mark.parametrize("start,end", [
    ("2026-02-30", None), ("20260301", None), ("2026-3-1", None), ("2026-W10-1", None), ("hoy", None),
    (None, "2026-03-01T00:00"), ("2026-03-02", "2026-03-01"), ("２０２６-03-01", None), ("2026-03-01\n", None)])
def test_invalid_ranges(start, end):
    with pytest.raises(ValueError):
        insights.parse_range(start, end)


def test_select_range_is_inclusive_and_drops_undated():
    rows = [row(d) for d in ("", "2026-02-28", "2026-03-01", "2026-03-02")]
    got = insights.select(rows, start=date(2026, 2, 28), end=date(2026, 3, 1))
    assert [r["day"] for r in got] == ["2026-02-28", "2026-03-01"]
    assert len(insights.select(rows)) == 4


# ── Export ────────────────────────────────────────────────────────


def export_rows():
    return [row("2026-03-01", .1), row("2026-03-02", .2, "s2", source="codex", project="web", model="gpt-x"),
            row("2026-03-02", 1e-7, "s2", source="codex", project="web", model="gpt-x"), row("", .4, "s3")]


def read_csv(rows, section):
    text = "".join(insights.export_csv(rows, section))
    assert text.startswith("\ufeff")
    return list(csv.DictReader(io.StringIO(text[1:], newline="")))


@pytest.mark.parametrize("section", insights.EXPORT_SECTIONS)
def test_every_section_adds_up(section):
    rows = export_rows()
    records = read_csv(rows, section)
    assert list(records[0]) == insights.EXPORT_COLUMNS[section]
    assert sum(float(r["api_equivalent_cost_usd"]) for r in records) == pytest.approx(.7, abs=1e-6)
    assert sum(int(r["total_tokens"]) for r in records) == 440
    body = json.loads("".join(insights.export_json(rows, section, {})))
    assert body["schemaVersion"] == 1 and "not an invoice" in body["notice"]
    assert len(body["records"]) == len(records)
    assert list(body["records"][0]) == insights.EXPORT_COLUMNS[section]


@pytest.mark.parametrize("text", ["=1+1", "+1", "-1", "@SUM(A1)", "\t=1", "\r=1", "\n=1", "  =1", "＝1"])
def test_csv_formulas_are_neutralised(text):
    rows = [row(project=text, model=text, branch=text, session=text)]
    for section in insights.EXPORT_SECTIONS:
        for record in read_csv(rows, section):
            for value in record.values():
                assert not value.lstrip().startswith(("=", "+", "-", "@", "＝"))
    assert read_csv(rows, "rows")[0]["project"] == "'" + text


def test_csv_quotes_separators():
    record = read_csv([row(project='a,"b"\n=c;')], "projects")[0]
    assert record["project"] == 'a,"b"\n=c;'


def test_export_has_no_full_paths_or_scientific_notation():
    rows = [row(cost=1e-7, project="/Users/someone/demo", session="C:\\Users\\someone\\log.jsonl", branch="feature/x")]
    for section in insights.EXPORT_SECTIONS:
        text = "".join(insights.export_csv(rows, section)) + "".join(insights.export_json(rows, section, {}))
        assert "someone" not in text
    record = read_csv(rows, "rows")[0]
    assert record["branch"] == "feature/x" and record["api_equivalent_cost_usd"] == "0.0000001"


def test_large_exports_are_streamed():
    rows = [row(session=f"s{n}") for n in range(3500)]
    chunks = list(insights.export_csv(rows, "rows"))
    assert len(chunks) == 4
    assert len(read_csv(rows, "rows")) == 3500
    assert len(list(insights.export_json(rows, "rows", {}))) == 4


def test_empty_export_is_valid():
    assert read_csv([], "daily") == []
    assert json.loads("".join(insights.export_json([], "daily", {})))["records"] == []


# ── HTTP ──────────────────────────────────────────────────────────


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKNGAUGE_PRICING", str(tmp_path / "pricing.json"))
    monkeypatch.setenv("TOKNGAUGE_CONFIG", str(tmp_path / "config.json"))
    today = date.today()
    rows = [row(today.isoformat(), 5, branch="main"), row((today - timedelta(days=1)).isoformat(), 2, "s2")]
    monkeypatch.setattr(cost_estimation, "get_usage_rows", lambda cfg=None: rows)
    app = FastAPI()
    app.include_router(insights_api.router)
    with TestClient(app) as c:
        yield c


def test_api_analysis(client):
    body = client.get("/api/insights/analysis", params={"period": "today"}).json()
    assert body["comparison"]["cost"]["delta"] == 3
    assert body["branches"]["branches"][0]["branch"] == "main"
    assert client.get("/api/insights/analysis", params={"period": "decade"}).status_code == 422
    assert client.get("/api/insights/analysis", params={"source": "nope"}).status_code == 422


def test_api_sessions_and_detail(client):
    body = client.get("/api/insights/sessions", params={"sort": "cost", "pageSize": 1}).json()
    assert (body["total"], body["pages"], body["sessions"][0]["id"]) == (2, 2, "s1")
    today = date.today().isoformat()
    assert client.get("/api/insights/sessions", params={"from": today, "to": today}).json()["total"] == 1
    detail = client.get("/api/insights/session", params={"id": "s2", "source": "claude"})
    assert detail.json()["cost"] == 2
    assert client.get("/api/insights/session", params={"id": "zz", "source": "claude"}).status_code == 404
    assert client.get("/api/insights/sessions", params={"page": 0}).status_code == 422


@pytest.mark.parametrize("path", ["/api/insights/sessions", "/api/export"])
@pytest.mark.parametrize("params", [{"from": "2026-13-01"}, {"to": "x"}, {"from": "2026-02-02", "to": "2026-02-01"}])
def test_api_bad_range_is_a_clear_400(client, path, params):
    r = client.get(path, params=params)
    assert r.status_code == 400
    assert "from" in r.json()["detail"] or "to" in r.json()["detail"]


def test_api_export_headers(client):
    r = client.get("/api/export", params={"section": "sessions", "from": "2020-01-01", "project": 'x"\r\nA: b'})
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/csv; charset=utf-8"
    assert r.headers["content-disposition"] == 'attachment; filename="tokngauge-sessions-2020-01-01_today.csv"'
    assert r.content.startswith(b"\xef\xbb\xbf")
    r = client.get("/api/export", params={"format": "json"})
    assert r.json()["schema"] == "tokngauge.export"
    assert client.get("/api/export", params={"format": "xls"}).status_code == 422
    assert client.get("/api/export", params={"section": "prompts"}).status_code == 422
