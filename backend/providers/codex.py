# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""OpenAI Codex CLI scanner — `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`.

Usage appears in two places:

* `event_msg` / `token_count`: `total_token_usage` (running total) and
  `last_token_usage` (last request). The same total is often written twice.
* `token_usage_record` (recent versions): one per API response, with its id.
  It also covers requests the running total leaves out, such as those that
  compact the context.

So one event is made per usage record, plus one per increase of the running
total that no record explains. In both, `input_tokens` already includes the
cached (and cache-write) tokens and `output_tokens` the reasoning ones.

A forked session or a subagent that inherits context starts with a replay of
its parent's history, usage included; replayed usage is matched against the
rest of the family and dropped.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..disk_cache import short_id
from ._base import (
    TOOL,
    TURN,
    USER,
    CharEvent,
    SessionSummary,
    UsageEvent,
    as_dict,
    as_int,
    home,
    iso_timestamp,
    iter_json_lines,
    normalize_model,
    parse_files,
    project_name_from_path,
)

ID = "codex"
DISPLAY = "Codex CLI"

_MARKERS = (
    b'"session_meta"', b'"turn_context"', b'"token_usage_record"', b'"token_count"',
    b'"user"', b'"assistant"', b'_call"',
)
_HEAD = 600  # record type, payload type and role are all near the start
_TOOL_TYPES = {"function_call", "custom_tool_call", "local_shell_call", "web_search_call"}
# Context that Codex sends with the user role.
_INJECTED = ("<environment_context", "<user_instructions", "<permissions", "<turn_aborted",
             "<skill", "# AGENTS.md instructions")


def base_dir() -> Path:
    env = os.environ.get("CODEX_HOME")
    return Path(env) if env else home() / ".codex"


def sessions_dir() -> Path:
    d = base_dir() / "sessions"
    if d.is_dir():
        return d
    return base_dir()


def is_available() -> bool:
    return base_dir().is_dir()


def _usage(raw: Any) -> tuple[int, int, int, int]:
    """(input including cache, cache read, cache write, output)."""
    u = as_dict(raw)
    return (as_int(u.get("input_tokens")), as_int(u.get("cached_input_tokens")),
            as_int(u.get("cache_write_input_tokens")), as_int(u.get("output_tokens")))


def _event(ts: str, model: str, u: tuple[int, int, int, int], context: int | None) -> UsageEvent:
    read = min(u[1], u[0])
    write = min(u[2], u[0] - read)
    return UsageEvent(ts, model, input=u[0] - read - write, output=u[3], cacheRead=read,
                      cacheWrite=write, contextTokens=context)


def _parent_id(meta: dict) -> str:
    spawn = as_dict(as_dict(as_dict(meta.get("source")).get("subagent")).get("thread_spawn"))
    return str(meta.get("forked_from_id") or meta.get("parent_thread_id")
               or spawn.get("parent_thread_id") or "")


def _text(content: Any) -> str:
    if isinstance(content, list):
        return " ".join(str(c.get("text", "")) if isinstance(c, dict) else str(c) for c in content)
    return str(content or "")


def _parse_session(filepath: Path) -> dict[str, Any]:
    meta: dict = {}
    parent = ""
    model = "unknown"
    # In file order: ["usage", UsageEvent, keys] | [TOOL|USER, timestamp] | ["text", CharEvent].
    # `keys` identify the same request in the replay of another file.
    items: list[list] = []
    unconfirmed: dict[tuple, list[list]] = {}  # records waiting for their token_count
    prev: tuple[int, int, int, int] | None = None
    pending_chars = 0

    for e in iter_json_lines(filepath, _MARKERS, _HEAD):
        etype = e.get("type")
        p = as_dict(e.get("payload"))
        ptype = p.get("type")
        ts = iso_timestamp(e.get("timestamp"))

        if etype == "session_meta":
            if not meta:
                meta, parent = p, _parent_id(p)
                meta.setdefault("timestamp", ts)
            elif not parent and p.get("id") != meta.get("id"):
                parent = str(p.get("id") or "")  # replayed header of the parent
        elif etype == "turn_context":
            settings = as_dict(as_dict(p.get("collaboration_mode")).get("settings"))
            name = p.get("model") or settings.get("model")
            if name:
                model = normalize_model(str(name))
        elif etype == "token_usage_record":
            u = _usage(p.get("usage"))
            if not any(u):
                continue
            name = normalize_model(str(p["model"])) if p.get("model") else model
            keys = [("response", short_id(p["response_id"]))] if p.get("response_id") else []
            item = ["usage", _event(ts, name, u, u[0]), keys]
            items.append(item)
            unconfirmed.setdefault(u, []).append(item)
        elif etype == "event_msg" and ptype == "token_count":
            info = as_dict(p.get("info"))
            if not info.get("total_token_usage"):
                continue
            total = _usage(info["total_token_usage"])
            last = _usage(info.get("last_token_usage"))
            if total == prev:
                continue
            if prev is None:
                # A running total that does not start at zero is history that
                # is not in this file.
                delta = last if any(last) and parent else total
            elif total[0] < prev[0] or total[3] < prev[3]:
                delta = last if any(last) else total  # the counter was reset
            else:
                delta = tuple(max(0, a - b) for a, b in zip(total, prev))
            prev = total
            if not any(delta):
                continue
            key = ("total", total)
            waiting = unconfirmed.get(delta) or unconfirmed.get(last)
            if waiting:
                waiting.pop(0)[2].append(key)
            else:
                context = last[0] if any(last) else None
                items.append(["usage", _event(ts, model, delta, context), [key]])
        elif etype == "response_item":
            if ptype in _TOOL_TYPES:
                items.append([TOOL, ts])
            elif p.get("role") == "user":
                text = _text(p.get("content"))
                pending_chars += len(text)
                if not text.lstrip().startswith(_INJECTED):
                    items.append([USER, ts])
            elif p.get("role") == "assistant":
                items.append(["text", CharEvent(ts, model, pending_chars, len(_text(p.get("content"))))])
                pending_chars = 0
    branch = str(as_dict(meta.get("git")).get("branch") or "")
    subagent = "subagent" in as_dict(meta.get("source")) or meta.get("source") == "subagent" \
        or bool(meta.get("parent_thread_id")) or meta.get("thread_source") == "subagent"
    for item in items:
        if item[0] == "usage":
            item[1].branch, item[1].subagent = branch, subagent
    return {"id": str(meta.get("id") or filepath.stem), "parent": parent, "cwd": str(meta.get("cwd") or ""),
            "start": iso_timestamp(meta.get("timestamp")), "items": items}


def _family(sid: str, parents: dict[str, str]) -> tuple[str, int]:
    """Oldest known ancestor and depth below it (safe against cycles)."""
    seen = {sid}
    while parents.get(sid) and parents[sid] not in seen:
        sid = parents[sid]
        seen.add(sid)
    return sid, len(seen)


def _build(name: str, data: dict, root: str, seen: set) -> SessionSummary:
    s = SessionSummary(source=ID, file=name, sessionId=data["id"], startTime=data["start"],
                       cwd=data["cwd"], project=project_name_from_path(data["cwd"]))
    items = data["items"]
    own: set = set()
    replayed: set[int] = set()
    for i, item in enumerate(items):
        if item[0] != "usage":
            continue
        # Running totals are only comparable within one family of sessions.
        keys = {(root, k) if k[0] == "total" else k for k in item[2]}
        if keys & seen:
            replayed.add(i)
        own |= keys
    seen |= own
    last_replayed = max(replayed, default=-1)

    measured = any(item[0] == "usage" for item in items)
    for i, item in enumerate(items):
        kind = item[0]
        if kind == "usage":
            if i not in replayed:
                s.add_event(item[1])
                s.add_activity(item[1].timestamp, TURN)
        elif i <= last_replayed:
            continue
        elif kind == "text":
            ev = item[1]
            s.inputChars += ev.inputChars
            s.outputChars += ev.outputChars
            if not measured:  # interrupted before any usage was written
                s.add_chars(ev)
                s.add_activity(ev.timestamp, TURN)
        else:
            s.add_activity(item[1], kind)
    return s


def scan() -> list[SessionSummary]:
    root = sessions_dir()
    if not root.is_dir():
        return []
    parsed = parse_files(ID, root.rglob("*.jsonl"), _parse_session)
    parents = {d["id"]: d["parent"] for _, d in parsed}
    # Parents first, so that they keep the usage and the replays lose it.
    order = sorted(parsed, key=lambda x: (_family(x[1]["id"], parents)[1], x[1]["start"], str(x[0])))
    seen: set = set()
    return [_build(path.name, d, _family(d["id"], parents)[0], seen) for path, d in order]
