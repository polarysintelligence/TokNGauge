# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""GitHub Copilot CLI scanner — `~/.copilot/session-state/{uuid}/events.jsonl`.

Real usage, best source first, chosen for each stretch between shutdowns:

1. `session.usage_record` (recent versions): one per model request.
2. `session.shutdown` → `modelMetrics`: totals per model. They normally
   accumulate over the whole session, so the previous shutdown is subtracted;
   some old versions restart from zero when a session is resumed, which shows
   in the counters (see `_restarted`). The difference is spread over the
   messages of the stretch so that each day gets its part.
3. Neither (crashed or still open, old version): estimated from characters, or
   from the real `outputTokens` of the messages that have it.

In 1 and 2 `inputTokens` includes cache reads and writes, and `outputTokens`
includes reasoning.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from ._base import (
    TOOL,
    TURN,
    USER,
    CharEvent,
    SessionSummary,
    UsageEvent,
    as_dict,
    as_int,
    as_list,
    home,
    iso_timestamp,
    iter_json_lines,
    normalize_model,
    parse_files,
    project_name_from_path,
)

ID = "copilot-cli"
DISPLAY = "Copilot CLI"

_MARKERS = (
    b'"session.start"', b'"session.model_change"', b'"session.usage_record"', b'"session.shutdown"',
    b'"user.message"', b'"assistant.message"', b'"tool.execution_start"',
)
_HEAD = 200  # the event type is the first key

Tokens = tuple  # (input including cache, output, cache read, cache write)


def base_dir() -> Path:
    return home() / ".copilot" / "session-state"


def is_available() -> bool:
    return base_dir().is_dir()


def _read_workspace_yaml(yaml_path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        with open(yaml_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if ":" in line and not line.startswith((" ", "\t")):
                    k, _, v = line.partition(":")
                    out[k.strip()] = v.strip()
    except OSError:
        pass
    return out


def _tokens(raw: Any) -> Tokens:
    u = as_dict(raw)
    return tuple(as_int(u.get(k)) for k in
                 ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens"))


def _event(ts: str, model: str, t: Tokens, context: int | None = None, subagent: bool = False) -> UsageEvent:
    total, output, read, write = t
    return UsageEvent(ts, model, input=max(0, total - read - write), output=output,
                      cacheRead=read, cacheWrite=write, contextTokens=context, subagent=subagent)


def _restarted(cur: dict[str, Tokens], prev: dict[str, Tokens],
               requests: int, prev_requests: int, messages: int) -> bool:
    """True if a shutdown's metrics cover only the last stretch of the session."""
    if any(c < p for m, old in prev.items() for c, p in zip(cur.get(m, (0, 0, 0, 0)), old)):
        return True
    # Both readings are possible: keep the one whose number of requests is
    # closer to the number of messages written in the stretch.
    return abs(requests - messages) < abs(requests - prev_requests - messages)


def _spread(delta: dict[str, Tokens], messages: list[CharEvent], ts: str) -> list[UsageEvent]:
    """Share each model's tokens among its messages, by output when known."""
    out: list[UsageEvent] = []
    for model, tokens in delta.items():
        if not any(tokens):
            continue
        targets = [m for m in messages if m.model == model] or messages
        if not targets:
            out.append(_event(ts, model, tokens))
            continue
        weights = [m.outputTokens for m in targets]
        if not all(weights):
            weights = [1] * len(targets)
        whole, done, given = sum(weights), 0, (0, 0, 0, 0)
        for m, w in zip(targets, weights):
            done += w
            upto = tuple(t * done // whole for t in tokens)  # exact total at the end
            out.append(_event(m.timestamp or ts, model, tuple(a - b for a, b in zip(upto, given))))
            given = upto
    return out


def _parse_events(filepath: Path) -> SessionSummary:
    s = SessionSummary(source=ID, file=filepath.name, sessionId=filepath.parent.name)
    current_model = "unknown"
    pending_chars = 0
    stretch: list[CharEvent] = []  # messages since the last shutdown
    has_records = False            # usage records since the last shutdown
    prev: dict[str, Tokens] = {}
    prev_requests = 0
    executed: list[str] = []
    requested: list[str] = []

    for event in iter_json_lines(filepath, _MARKERS, _HEAD):
        etype = event.get("type")
        data = as_dict(event.get("data"))
        ts = iso_timestamp(event.get("timestamp"))

        if etype == "session.start":
            s.sessionId = str(data.get("sessionId") or s.sessionId)
            s.startTime = iso_timestamp(data.get("startTime")) or ts
            if data.get("selectedModel"):
                current_model = normalize_model(str(data["selectedModel"]))
        elif etype == "session.model_change":
            if data.get("newModel"):
                current_model = normalize_model(str(data["newModel"]))
        elif etype == "user.message":
            s.add_activity(ts, USER)
            chars = len(str(data.get("content") or ""))
            chars += sum(len(str(a)) for a in as_list(data.get("attachments")))
            s.inputChars += chars
            pending_chars += chars
        elif etype == "assistant.message":
            s.add_activity(ts, TURN)
            chars = len(str(data.get("content") or "")) + len(str(data.get("reasoningText") or ""))
            for tr in as_list(data.get("toolRequests")):
                requested.append(ts)
                chars += len(str(as_dict(tr).get("arguments", "")))
            s.outputChars += chars
            model = normalize_model(str(data["model"])) if data.get("model") else current_model
            stretch.append(CharEvent(ts, model, pending_chars, chars, as_int(data.get("outputTokens"))))
            pending_chars = 0
        elif etype == "tool.execution_start":
            executed.append(ts)
        elif etype == "session.usage_record":
            usage = as_dict(data.get("usage"))
            t = _tokens(usage)
            if any(t):
                has_records = True
                model = normalize_model(str(usage.get("model") or current_model))
                s.add_event(_event(ts, model, t, t[0], bool(event.get("agentId"))))
        elif etype == "session.shutdown":
            cur: dict[str, Tokens] = {}
            requests = 0
            for name, metrics in as_dict(data.get("modelMetrics")).items():
                metrics = as_dict(metrics)
                model = normalize_model(str(name))
                old = cur.get(model, (0, 0, 0, 0))
                cur[model] = tuple(a + b for a, b in zip(old, _tokens(metrics.get("usage"))))
                requests += as_int(as_dict(metrics.get("requests")).get("count"))
            if not has_records:
                base = {} if _restarted(cur, prev, requests, prev_requests, len(stretch)) else prev
                delta = {m: tuple(a - b for a, b in zip(t, base.get(m, (0, 0, 0, 0))))
                         for m, t in cur.items()}
                spread = _spread(delta, stretch, ts)
                for ev in spread:
                    s.add_event(ev)
                if not spread:  # a shutdown that lost its metrics
                    for ev in stretch:
                        s.add_chars(ev)
            prev, prev_requests, stretch, has_records = cur, requests, [], False

    if not has_records:
        for ev in stretch:
            s.add_chars(ev)
    # Every execution is also a request: count one of the two, not both.
    for ts in executed or requested:
        s.add_activity(ts, TOOL)
    return s


def scan() -> list[SessionSummary]:
    base = base_dir()
    if not base.is_dir():
        return []
    out: list[SessionSummary] = []
    for path, parsed in parse_files(ID, base.glob("*/events.jsonl"), _parse_events):
        cwd = _read_workspace_yaml(path.parent / "workspace.yaml").get("cwd", "")
        out.append(replace(parsed, cwd=cwd, project=project_name_from_path(cwd)))
    return out
