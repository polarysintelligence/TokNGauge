# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Usage counting and cost aggregation. Every log here is invented."""
from __future__ import annotations

import json
import logging
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import cost_estimation as ce  # noqa: E402
from backend import pricing, providers  # noqa: E402
from backend.providers import (  # noqa: E402
    _base, claude, codex, copilot_cli, copilot_vscode, cursor, gemini)


# ── Fixtures ───────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Empty home for every provider, own config and prices, clean caches."""
    root = tmp_path / "home"
    root.mkdir()
    monkeypatch.setenv("TOKNGAUGE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("TOKNGAUGE_PRICING", str(tmp_path / "pricing.json"))
    monkeypatch.setattr(claude, "base_dirs", lambda: [root / "claude"])
    monkeypatch.setattr(codex, "base_dir", lambda: root / "codex")
    monkeypatch.setattr(copilot_cli, "base_dir", lambda: root / "copilot")
    monkeypatch.setattr(copilot_vscode, "vscode_workspace_storage", lambda: root / "vscode")
    monkeypatch.setattr(cursor, "workspace_storage", lambda: root / "cursor")
    monkeypatch.setattr(gemini, "base_dir", lambda: root / "gemini")
    _base.clear_parse_cache()
    pricing.reload()
    ce.invalidate_cache()
    yield root
    ce.invalidate_cache()
    pricing._cache = None


@pytest.fixture
def madrid(monkeypatch):
    if not hasattr(time, "tzset"):
        pytest.skip("needs time.tzset")
    monkeypatch.setenv("TZ", "Europe/Madrid")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def write(path: Path, entries: list) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(e if isinstance(e, str) else json.dumps(e) for e in entries) + "\n",
                    encoding="utf-8")
    return path


def assistant(mid, ts="2026-11-03T10:00:00Z", out=10, *, inp=100, read=1000, w5=0, w1h=0, sid="s1",
              model="claude-opus-5-6", content=(), speed="standard", **extra):
    return {"type": "assistant", "timestamp": ts, "sessionId": sid, "requestId": f"req-{mid}",
            "message": {"id": mid, "model": model, "content": list(content), "usage": {
                "input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": read,
                "cache_creation_input_tokens": w5 + w1h, "speed": speed,
                "cache_creation": {"ephemeral_5m_input_tokens": w5, "ephemeral_1h_input_tokens": w1h}}},
            **extra}


def prompt(text="hello", ts="2026-11-03T09:59:00Z", **extra):
    return {"type": "user", "timestamp": ts, "message": {"role": "user", "content": text}, **extra}


def tool_use(tid):
    return {"type": "tool_use", "id": tid, "name": "Bash", "input": {}}


def usage(inp, cached, out, reasoning=0):
    return {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out,
            "reasoning_output_tokens": reasoning, "total_tokens": inp + out}


def meta(sid, ts="2026-11-03T10:00:00Z", **extra):
    return {"type": "session_meta", "timestamp": ts,
            "payload": {"id": sid, "timestamp": ts, "cwd": "/w/codex-app", **extra}}


def turn(model):
    return {"type": "turn_context", "payload": {"model": model}}


def tokens(total, last, ts="2026-11-03T10:01:00Z"):
    return {"type": "event_msg", "timestamp": ts, "payload": {"type": "token_count", "info": {
        "total_token_usage": usage(*total), "last_token_usage": usage(*last)}}}


def record(rid, u, ts="2026-11-03T10:01:00Z", **extra):
    return {"type": "token_usage_record", "timestamp": ts,
            "payload": {"response_id": rid, "usage": usage(*u), **extra}}


def copilot_message(ts="2026-11-03T10:00:00Z", out=None, model="claude-opus-5.5", content="x" * 40, **data):
    if out is not None:
        data["outputTokens"] = out
    return {"type": "assistant.message", "timestamp": ts, "data": {"content": content, "model": model, **data}}


def shutdown(models, ts="2026-11-03T11:00:00Z"):
    return {"type": "session.shutdown", "timestamp": ts, "data": {"modelMetrics": {
        name: {"requests": {"count": n}, "usage": {
            "inputTokens": i, "outputTokens": o, "cacheReadTokens": r, "cacheWriteTokens": w,
            "reasoningTokens": 1}}
        for name, (n, i, o, r, w) in models.items()}}}


def copilot(root, *events, sid="c1", cwd="/w/copilot-app"):
    d = root / "copilot" / sid
    write(d / "events.jsonl", [{"type": "session.start", "timestamp": "2026-11-03T10:00:00Z",
                                "data": {"sessionId": sid, "startTime": "2026-11-03T10:00:00Z"}}, *events])
    (d / "workspace.yaml").write_text(f"cwd: {cwd}\n", encoding="utf-8")


def totals(s):
    return (s.measuredInputTokens, s.measuredOutputTokens, s.measuredCacheReadTokens, s.measuredCacheWriteTokens)


# ── Claude ─────────────────────────────────────────────────────────


def test_claude_repeated_lines_count_once_with_the_final_usage(isolated):
    write(isolated / "claude/projects/-w-app/s1.jsonl", [
        prompt(uuid="u1"),
        assistant("m1", out=1, content=[{"type": "text", "text": "a"}]),
        assistant("m1", "2026-11-03T10:00:02Z", out=50, content=[tool_use("t1")]),
        assistant("m1", "2026-11-03T10:00:03Z", out=50, content=[tool_use("t1"), tool_use("t2")]),
        {"type": "user", "timestamp": "2026-11-03T10:00:04Z",
         "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}},
        prompt("injected", isMeta=True),
        assistant("m2", out=7),
    ])
    [s] = claude.scan()
    assert totals(s) == (200, 57, 2000, 0)
    assert (s.turns, s.toolCalls, s.userMessages) == (2, 2, 1)
    assert s.events[0].contextTokens == 1100


def test_claude_message_copied_to_a_resumed_session_counts_once(isolated):
    old = [prompt(uuid="u1"), assistant("m1"), assistant("m2")]
    write(isolated / "claude/projects/-w-app/zz-old.jsonl",
          [{**e, "sessionId": "zz-old"} for e in old])
    write(isolated / "claude/projects/-w-app/aa-new.jsonl",
          [{**e, "sessionId": "aa-new"} for e in [*old, assistant("m3", "2026-11-04T10:00:00Z")]])
    for _ in range(2):  # same answer from the cache
        found = {s.sessionId: s for s in claude.scan()}
        assert found["zz-old"].turns == 2 and found["zz-old"].userMessages == 1
        assert found["aa-new"].turns == 1 and found["aa-new"].userMessages == 0


def test_claude_pure_copy_is_not_a_session(isolated):
    for name in ("a", "b"):
        write(isolated / f"claude/projects/-w-app/{name}.jsonl", [assistant("m1", sid="a")])
    assert [s.sessionId for s in claude.scan()] == ["a"]


def test_claude_subagents_belong_to_their_session_and_project(isolated):
    p = isolated / "claude/projects/-w-my-cool-app"
    write(p / "s1.jsonl", [assistant("m1", cwd="/w/my-cool-app", gitBranch="feat/x")])
    write(p / "s1/subagents/agent-1.jsonl",
          [prompt("task", isSidechain=True), assistant("m2", cwd="/tmp/worktree", isSidechain=True)])
    write(p / "s1/subagents/workflows/w1/agent-2.jsonl", [assistant("m3")])
    [s] = claude.scan()
    assert (s.sessionId, s.project, s.turns, s.userMessages) == ("s1", "my-cool-app", 3, 0)
    assert sorted((e.subagent, e.branch) for e in s.events) == [(False, "feat/x"), (True, ""), (True, "")]


def test_claude_project_falls_back_to_the_slug(isolated):
    write(isolated / "claude/projects/-w-app/s1.jsonl", [assistant("m1")])
    assert claude.scan()[0].project == "app"


def test_claude_cache_ttl_and_fast_change_the_cost(isolated):
    write(isolated / "claude/projects/-w-app/s1.jsonl", [
        assistant("m1", inp=0, out=0, read=0, w5=1_000_000),
        assistant("m2", inp=0, out=0, read=0, w1h=1_000_000),
        assistant("m3", inp=0, out=1_000_000, read=0),
        assistant("m4", inp=0, out=1_000_000, read=0, speed="fast"),
    ])
    assert [r["cost"] for r in ce.get_usage_rows()] == pytest.approx([5.0, 8.0, 20.0, 40.0])
    assert [(r["cacheWrite"], r["cacheWriteLong"]) for r in ce.get_usage_rows()][:2] == [
        (1_000_000, 0), (0, 1_000_000)]


def test_claude_synthetic_and_corrupt_lines_are_ignored(isolated):
    write(isolated / "claude/projects/-w-app/s1.jsonl", [
        "{broken \"assistant\"", '["assistant"]', '{"type": "assistant", "message": null}',
        assistant("m0", model="<synthetic>"), assistant("m1")])
    assert [(r["model"], r["output"]) for r in ce.get_usage_rows()] == [("claude-opus-5-6", 10)]


# ── Codex ──────────────────────────────────────────────────────────


def test_codex_deltas_cache_repeats_and_model_change(isolated):
    write(isolated / "codex/sessions/2026/11/03/rollout-a.jsonl", [
        meta("a", git={"branch": "dev"}), turn("gpt-6.2-sol"),
        tokens((1000, 600, 50, 40), (1000, 600, 50, 40)),
        tokens((1000, 600, 50, 40), (1000, 600, 50, 40)),  # written twice
        turn("gpt-6.3-astra"),
        tokens((3000, 2100, 80, 60), (2000, 1500, 30, 20)),
    ])
    [s] = codex.scan()
    assert [(e.model, e.input, e.cacheRead, e.output, e.contextTokens, e.branch) for e in s.events] == [
        ("gpt-6.2-sol", 400, 600, 50, 1000, "dev"), ("gpt-6.3-astra", 500, 1500, 30, 2000, "dev")]


def test_codex_counter_reset(isolated):
    write(isolated / "codex/sessions/rollout-a.jsonl", [
        meta("a"), turn("gpt-6.2-sol"), tokens((1000, 0, 50), (1000, 0, 50)), tokens((300, 100, 5), (300, 100, 5))])
    assert totals(codex.scan()[0]) == (1200, 55, 100, 0)


def test_codex_usage_records_are_not_added_to_the_running_total(isolated):
    write(isolated / "codex/sessions/rollout-a.jsonl", [
        meta("a"), turn("gpt-6.2-sol"),
        record("r1", (1000, 600, 50)), tokens((1000, 600, 50), (1000, 600, 50)),
        record("r2", (5000, 4000, 70)),  # compaction: missing from the running total
        tokens((1000, 600, 50), (1000, 600, 50)),
        tokens((1200, 700, 60), (200, 100, 10)),  # and one without record
    ])
    [s] = codex.scan()
    assert s.turns == 3
    assert totals(s) == (400 + 1000 + 100, 130, 4700, 0)


@pytest.mark.parametrize("link", [{"forked_from_id": "a"}, {"parent_thread_id": "a"},
                                  {"source": {"subagent": {"thread_spawn": {"parent_thread_id": "a"}}}}])
def test_codex_fork_does_not_count_its_parents_history(isolated, link):
    history = [turn("gpt-6.2-sol"), tokens((1000, 600, 50), (1000, 600, 50)),
               tokens((3000, 2100, 80), (2000, 1500, 30))]
    write(isolated / "codex/sessions/rollout-2.jsonl", [meta("a"), *history])
    # Replayed with new timestamps; the child sorts before its parent.
    replay = [{**e, "timestamp": "2026-11-05T10:00:00Z"} for e in history]
    write(isolated / "codex/sessions/rollout-1.jsonl", [
        meta("b", "2026-11-01T10:00:00Z", **link), meta("a"), *replay,
        tokens((3500, 2300, 90), (500, 200, 10), "2026-11-05T10:05:00Z")])
    found = {s.sessionId: s for s in codex.scan()}
    assert totals(found["a"]) == (900, 80, 2100, 0)
    assert totals(found["b"]) == (300, 10, 200, 0)
    assert found["b"].events[0].subagent is ("forked_from_id" not in link)


def test_codex_independent_sessions_with_equal_usage_both_count(isolated):
    for sid in ("a", "b"):
        write(isolated / f"codex/sessions/rollout-{sid}.jsonl",
              [meta(sid), turn("gpt-6.2-sol"), tokens((10, 0, 5), (10, 0, 5))])
    assert sum(s.measuredOutputTokens for s in codex.scan()) == 10


# ── Copilot CLI ────────────────────────────────────────────────────


def test_copilot_cumulative_shutdowns(isolated):
    copilot(isolated, copilot_message(out=10),
            shutdown({"claude-opus-5.5": (1, 1000, 10, 700, 200)}),
            copilot_message("2026-11-04T10:00:00Z", out=20),
            shutdown({"claude-opus-5.5": (2, 3000, 30, 2500, 300)}, "2026-11-04T11:00:00Z"),
            shutdown({"claude-opus-5.5": (2, 3000, 30, 2500, 300)}, "2026-11-04T12:00:00Z"))
    [s] = copilot_cli.scan()
    assert totals(s) == (200, 30, 2500, 300)
    assert s.project == "copilot-app"
    assert [(e.model, e.timestamp[:10], e.output) for e in s.events] == [
        ("claude-opus-5-5", "2026-11-03", 10), ("claude-opus-5-5", "2026-11-04", 20)]


def test_copilot_old_versions_restart_the_metrics(isolated):
    one, two = copilot_message(out=10), copilot_message(out=5)
    copilot(isolated, one, shutdown({"gpt-5.4": (1, 1000, 10, 0, 0)}),
            two, two, two, shutdown({"gpt-5.4": (3, 4000, 15, 0, 0)}))
    assert totals(copilot_cli.scan()[0]) == (5000, 25, 0, 0)


def test_copilot_usage_records_win_over_shutdown(isolated):
    def rec(i, o, r, **extra):
        return {"type": "session.usage_record", "timestamp": "2026-11-03T10:00:00Z", "data": {"usage": {
            "model": "claude-opus-5.5", "inputTokens": i, "outputTokens": o, "cacheReadTokens": r,
            "cacheWriteTokens": 0}}, **extra}
    copilot(isolated, copilot_message(out=10), rec(1000, 10, 900), rec(500, 5, 0, agentId="x"),
            shutdown({"claude-opus-5.5": (2, 1500, 15, 900, 0)}))
    [s] = copilot_cli.scan()
    assert totals(s) == (600, 15, 900, 0)
    assert [(e.contextTokens, e.subagent) for e in s.events] == [(1000, False), (500, True)]


def test_copilot_stretch_without_shutdown_is_estimated(isolated):
    copilot(isolated, copilot_message(out=10), shutdown({"claude-opus-5.5": (1, 1000, 10, 0, 0)}),
            copilot_message(out=100), copilot_message(content="y" * 80))
    d = ce.get_cost_data()
    rows = ce.get_usage_rows()
    assert [(r["measured"], r["output"]) for r in rows] == [(True, 10), (False, 100), (False, 20)]
    assert d["sessions"][0]["measured"] is False
    assert 0 < d["summary"]["estimatedCostUSD"] < d["summary"]["totalCostUSD"]


def test_copilot_uses_githubs_rates_and_reports_credits(isolated, monkeypatch):
    channels = []
    real = pricing.event_cost

    def spy(*a, **k):
        channels.append(k.get("channel"))
        return real(*a, **k)
    monkeypatch.setattr(pricing, "event_cost", spy)
    copilot(isolated, copilot_message(out=1), shutdown({"gpt-5.6-sol": (1, 1_000_000, 0, 0, 0)}))
    write(isolated / "codex/sessions/r.jsonl",
          [meta("a"), turn("gpt-5.6-sol"), tokens((100, 0, 0), (100, 0, 0))])
    d = ce.get_cost_data()
    assert sorted(channels, key=str) == [None, "copilot"]
    assert d["byProvider"]["copilot-cli"]["cost"] == pytest.approx(4.0)
    assert d["byModel"]["gpt-5.6-sol"]["copilotCredits"] == pytest.approx(400.0)


def test_copilot_tools_are_counted_once(isolated):
    call = {"type": "tool.execution_start", "timestamp": "2026-11-03T10:00:01Z", "data": {}}
    copilot(isolated, copilot_message(out=1, toolRequests=[{"arguments": "x"}]), call)
    assert copilot_cli.scan()[0].toolCalls == 1


# ── Gemini (documented format, invented data) ──────────────────────


def test_gemini_chats_logs_and_migrated_copies(isolated):
    def reply(**extra):
        return {"id": "m2", "type": "gemini", "timestamp": "2026-11-03T10:00:05Z", "content": "hi",
                "model": "gemini-3.1-pro-preview", **extra}
    used = {"input": 1000, "cached": 800, "output": 50, "thoughts": 30, "tool": 5, "total": 1085}
    ask = {"id": "m1", "type": "user", "timestamp": "2026-11-03T10:00:00Z", "content": [{"text": "hey"}]}
    head = {"sessionId": "g1", "projectHash": "h", "startTime": "2026-11-03T10:00:00Z", "kind": "main"}
    tmp = isolated / "gemini/tmp/proj"
    write(tmp / "chats/session-2026-11-03T10-00-g1.jsonl", [
        head, ask, reply(), reply(tokens=used, toolCalls=[{"id": "t"}]),
        {"$set": {"lastUpdated": "2026-11-03T10:00:06Z"}}, {"$rewindTo": "m1"}])
    (tmp / "chats/session-2026-11-03T10-00-g1.json").write_text(
        json.dumps({**head, "messages": [ask, reply(tokens=used)]}), encoding="utf-8")
    write(tmp / "chats/g1/sub.jsonl", [{**head, "sessionId": "sub", "kind": "subagent"}, reply(tokens=used)])
    (tmp / "logs.json").write_text(json.dumps([
        {"sessionId": "g1", "messageId": 0, "type": "user", "message": "hey", "timestamp": "2026-11-03T10:00:00Z"},
        {"sessionId": "g2", "messageId": 0, "type": "user", "message": "yo", "timestamp": "2026-11-04T10:00:00Z"},
    ]), encoding="utf-8")
    (tmp / ".project_root").write_text("/w/gem-app", encoding="utf-8")
    found = {s.sessionId: s for s in gemini.scan()}
    assert set(found) == {"g1", "g2"}
    s = found["g1"]
    assert totals(s) == (2 * 205, 2 * 80, 2 * 800, 0)
    assert (s.userMessages, s.turns, s.toolCalls, s.project) == (1, 2, 1, "gem-app")
    assert sorted(e.subagent for e in s.events) == [False, True]
    assert {e.model for e in s.events} == {"gemini-3.1-pro"}
    assert found["g2"].userMessages == 1


# ── Days, totals and response shape ────────────────────────────────


def test_session_crossing_local_midnight_is_split(isolated, madrid):
    # 22:30Z and 23:30Z are 23:30 and 00:30 in Madrid (UTC+1).
    write(isolated / "claude/projects/-w-app/s1.jsonl", [
        assistant("m1", "2026-11-03T22:30:00Z", out=100), assistant("m2", "2026-11-03T23:30:00Z", out=300)])
    d = ce.get_cost_data()
    series = d["timeSeries"]
    assert {k: (v["sessions"], v["outputTokens"]) for k, v in series.items()} == {
        "2026-11-03": (1, 100), "2026-11-04": (1, 300)}
    assert d["summary"]["sessionCount"] == 1
    assert ce.get_cost_data(period="monthly")["timeSeries"]["2026-11"]["sessions"] == 1
    assert [r["day"] for r in ce.get_usage_rows()] == ["2026-11-03", "2026-11-04"]
    assert d["sessions"][0]["lastActivity"].startswith("2026-11-04T00:30:00")


def test_days_filter_and_today_use_local_event_dates(isolated, madrid, monkeypatch):
    now = datetime(2026, 11, 5, 0, 15).astimezone()  # 23:15Z of the 4th
    monkeypatch.setattr(ce, "_today", lambda: now)
    at = [now - timedelta(minutes=5), now - timedelta(minutes=30), now - timedelta(days=2)]
    write(isolated / "claude/projects/-w-app/s1.jsonl", [
        assistant(f"m{i}", t.isoformat(), out=10 ** i, inp=0, read=0) for i, t in enumerate(at)])
    out = {n: ce.get_cost_data(days=n)["summary"]["totalOutputTokens"] for n in (1, 2, 3)}
    assert out == {1: 1, 2: 11, 3: 111}
    s = ce.get_cost_data()["summary"]
    assert s["todayCostUSD"] == pytest.approx(20 / 1e6)
    assert s["todaySessionCount"] == 1
    assert ce.get_cost_data(days=1)["sessions"][0]["outputTokens"] == 1


def test_every_breakdown_adds_up_and_cache_is_included(isolated):
    write(isolated / "claude/projects/-w-app/s1.jsonl",
          [assistant("m1", w5=7, w1h=5), assistant("m2", model="claude-sonnet-5-5")])
    copilot(isolated, copilot_message(out=10), shutdown({"claude-opus-5.5": (1, 1000, 10, 700, 200)}))
    write(isolated / "codex/sessions/r.jsonl",
          [meta("a"), turn("mystery-9"), tokens((100, 40, 5), (100, 40, 5))])
    d = ce.get_cost_data()
    s = d["summary"]
    assert s["totalTokens"] == (s["totalInputTokens"] + s["totalOutputTokens"]
                                + s["totalCacheReadTokens"] + s["totalCacheWriteTokens"])
    assert s["totalCacheWriteTokens"] == 212
    assert s["unpricedModels"] == ["mystery-9"] and s["unpricedTokens"] == 105
    assert d["byModel"]["mystery-9"]["priced"] is False
    assert d["byModel"]["claude-sonnet-5-5"]["priced"] is True
    rows = ce.get_usage_rows()
    assert sum(r["cost"] for r in rows) == pytest.approx(s["totalCostUSD"], abs=1e-6)
    for name in ("byProject", "byProvider", "byModel", "timeSeries"):
        group = d[name].values()
        assert sum(b["cost"] for b in group) == pytest.approx(s["totalCostUSD"], abs=1e-3), name
        for key, total in (("inputTokens", "totalInputTokens"), ("cacheReadTokens", "totalCacheReadTokens"),
                           ("cacheWriteTokens", "totalCacheWriteTokens")):
            assert sum(b[key] for b in group) == s[total], (name, key)
    assert set(rows[0]) == {"ts", "day", "source", "project", "branch", "subagent", "sessionId", "model", "input",
                            "output", "cacheRead", "cacheWrite", "cacheWriteLong", "cost", "priced", "measured"}
    json.dumps(d)  # no internal objects leak into the response


def test_premium_requests_are_not_multiplied_by_the_number_of_models(isolated):
    write(isolated / "claude/projects/-w-app/s1.jsonl",
          [assistant("m1", model="mystery-1"), assistant("m2", model="mystery-2")])
    assert ce.get_cost_data()["byProvider"]["claude"]["premiumRequests"] == 2.0


def test_session_ids_are_unique(isolated):
    for slug in ("-w-a", "-w-b"):
        write(isolated / f"claude/projects/{slug}/same.jsonl", [assistant(f"m{slug}", sid="same")])
    ids = [r["sessionId"] for r in ce.get_usage_rows()]
    assert len(set(ids)) == 2 and all(ids)


# ── Robustness ─────────────────────────────────────────────────────


def test_failing_provider_is_reported_without_details(isolated, monkeypatch, caplog):
    write(isolated / "claude/projects/-w-app/s1.jsonl", [assistant("m1")])
    (isolated / "codex").mkdir()

    def boom():
        raise RuntimeError("secret prompt text")
    monkeypatch.setattr(codex, "scan", boom)
    with caplog.at_level(logging.WARNING):
        assert len(providers.scan_all()) == 1
    assert "codex" in caplog.text and "RuntimeError" in caplog.text
    assert "secret" not in caplog.text


def test_corrupt_file_does_not_hide_the_others(isolated, caplog):
    chats = isolated / "gemini/tmp/p/chats"
    chats.mkdir(parents=True)
    (chats / "bad.json").write_bytes(b"\xff\xfe{nope")
    (chats / "good.json").write_text(json.dumps({"sessionId": "ok", "messages": [
        {"id": "1", "type": "gemini", "tokens": {"input": 1, "output": 1}, "model": "gemini-3.1-pro"}]}))
    with caplog.at_level(logging.WARNING):
        assert [s.sessionId for s in gemini.scan()] == ["ok"]
    assert "skipped 1" in caplog.text and "bad.json" not in caplog.text


def test_parse_cache_reuses_and_refreshes(isolated):
    path = write(isolated / "claude/projects/-w-app/s1.jsonl", [assistant("m1")])
    calls = []

    def parser(p):
        calls.append(p)
        return p.read_text()
    for _ in range(2):
        _base.parse_files("t", [path], parser)
    assert len(calls) == 1
    write(path, [assistant("m1"), assistant("m2")])
    _base.parse_files("t", [path], parser)
    assert len(calls) == 2
    assert _base.parse_files("t", [], parser) == [] and _base._parse_cache["t"] == {}


@pytest.mark.parametrize("raw", ["2026-11-03T10:00:00Z", "2026-11-03T10:00:00.1234567Z",
                                 "2026-11-03T11:00:00+01:00", "2026-11-03T10:00:00", 1793700000, 1793700000000])
def test_timestamps(raw):
    assert _base.parse_timestamp(raw).timestamp() == pytest.approx(1793700000, abs=1)


@pytest.mark.parametrize("raw", ["", None, "nonsense", True, {}, 10 ** 30])
def test_bad_timestamps(raw):
    assert _base.parse_timestamp(raw) is None
