# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Gemini CLI scanner.

Written from the public source of the CLI (`chatRecordingTypes.ts` and
`chatRecordingService.ts`); it has NOT been checked against real logs.

* `~/.gemini/tmp/{project}/chats/session-*.json` — one JSON object with
  `sessionId`, `startTime` and `messages`.
* `~/.gemini/tmp/{project}/chats/session-*.jsonl` — a metadata line, then one
  message per line. A message is written again with the same `id` when it gains
  tokens or tool calls (the last one wins); `{"$set": …}` updates the metadata.
  `$rewindTo` hides messages from the chat, but they were paid for and count.
* `~/.gemini/tmp/{project}/chats/{parent session}/*.jsonl` — subagents.
* `~/.gemini/tmp/{project}/logs.json` — the prompts only, without usage. It is
  used just for sessions that have no chat file.

In `tokens`, `input` includes `cached`; `thoughts` is billed as output but is
not part of `output`, and `tool` as input but is not part of `input`.
"""
from __future__ import annotations

import json
import os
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

ID = "gemini"
DISPLAY = "Gemini CLI"

_USER_TYPES = ("user", "human", "user_prompt", "userMessage")
_MODEL_TYPES = ("gemini", "model", "assistant", "modelResponse")


def base_dir() -> Path:
    env = os.environ.get("GEMINI_HOME")
    return Path(env) if env else home() / ".gemini"


def is_available() -> bool:
    return base_dir().is_dir()


def _first_int(raw: dict, *names: str) -> int:
    return next((as_int(raw[n]) for n in names if raw.get(n) is not None), 0)


def _usage(raw: Any, ts: str, model: str) -> UsageEvent | None:
    t = as_dict(raw)
    prompt = _first_int(t, "input", "input_tokens")
    cached = min(prompt, _first_int(t, "cached", "cached_tokens"))
    tool = as_int(t.get("tool"))
    output = _first_int(t, "output", "output_tokens") + as_int(t.get("thoughts"))
    if not (prompt or tool or output):
        return None
    return UsageEvent(ts, model, input=prompt - cached + tool, output=output,
                      cacheRead=cached, contextTokens=prompt + tool)


def _length(content: Any) -> int:
    if isinstance(content, list):
        return sum(_length(p) for p in content)
    if isinstance(content, dict):
        return len(str(content.get("text", "")))
    return len(str(content or ""))


def _parse_chat(filepath: Path) -> dict[str, Any]:
    meta: dict = {}
    messages: dict[str, dict] = {}

    def add(raw: Any) -> None:
        if isinstance(raw, dict) and (raw.get("type") or raw.get("role")):
            messages[str(raw.get("id") or f"#{len(messages)}")] = raw

    if filepath.suffix == ".jsonl":
        for entry in iter_json_lines(filepath, (b"{",)):
            update = as_dict(entry.get("$set"))
            if update:
                meta.update(update)
                for m in as_list(update.get("messages")):
                    add(m)
            elif entry.get("type") or entry.get("role"):
                add(entry)
            elif entry.get("sessionId"):
                meta.update(entry)
    else:
        data = json.loads(filepath.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            meta = data
            for m in as_list(data.get("messages")):
                add(m)
    return {"id": str(meta.get("sessionId") or filepath.stem),
            "start": iso_timestamp(meta.get("startTime")), "messages": _reduce(messages)}


def _reduce(messages: dict[str, dict]) -> list[tuple]:
    """Keep counts only: (id, kind, timestamp, chars, tool calls, model, usage)."""
    out: list[tuple] = []
    for mid, m in messages.items():
        role = m.get("type") or m.get("role")
        kind = USER if role in _USER_TYPES else TURN if role in _MODEL_TYPES else None
        if kind is None:
            continue
        ts = iso_timestamp(m.get("timestamp"))
        model = normalize_model(str(m.get("model") or ""))
        usage = _usage(m.get("tokens") or m.get("usage"), ts, model) if kind == TURN else None
        chars = _length(m.get("content") or m.get("parts") or m.get("text"))
        out.append((mid, kind, ts, chars, len(as_list(m.get("toolCalls"))), model, usage))
    return out


def _parse_logs(filepath: Path) -> dict[str, list[tuple]]:
    """logs.json: an array of {sessionId, messageId, type, message, timestamp}."""
    sessions: dict[str, dict[str, dict]] = {}
    for n, entry in enumerate(as_list(json.loads(filepath.read_text(encoding="utf-8")))):
        if isinstance(entry, dict):
            sid = str(entry.get("sessionId") or entry.get("session_id") or "default")
            sessions.setdefault(sid, {})[f"log#{n}"] = {
                **entry, "content": entry.get("message") or entry.get("content"),
                "timestamp": entry.get("timestamp") or entry.get("time")}
    return {sid: _reduce(messages) for sid, messages in sessions.items()}


def _project(tmp_dir: Path) -> str:
    try:
        root = (tmp_dir / ".project_root").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        root = ""
    return project_name_from_path(root) if root else "gemini"


def scan() -> list[SessionSummary]:
    base = base_dir()
    if not base.is_dir():
        return []

    # Chat file → (parent session if it is a subagent, tmp/{project} directory)
    chats: dict[Path, tuple[str, Path | None]] = {}
    for d in [p for p in base.glob("tmp/*/chats") if p.is_dir()]:
        for path in d.rglob("*.json*"):
            parts = path.relative_to(d).parts
            if path.suffix in (".json", ".jsonl"):
                chats[path] = (parts[0] if len(parts) > 1 else "", d.parent)
    for sub in ("chats", "sessions"):  # older layout
        for path in (base / sub).glob("*.json"):
            chats[path] = ("", None)

    sessions: dict[str, SessionSummary] = {}
    seen: set[tuple[str, str]] = set()

    def add(sid: str, own_id: str, path: Path, tmp_dir: Path | None, start: str, messages: list[tuple]) -> None:
        s = sessions.get(sid)
        if s is None:
            s = sessions[sid] = SessionSummary(source=ID, sessionId=sid, file=path.name, startTime=start,
                                               project=_project(tmp_dir) if tmp_dir else "gemini")
        pending = 0
        for mid, kind, ts, chars, tools, model, usage in messages:
            # The same chat can exist as .json and as its migrated .jsonl.
            key = (own_id, mid if not mid.startswith("#") else f"{path}{mid}")
            if key in seen:
                continue
            seen.add(key)
            s.add_activity(ts, kind)
            if kind == USER:
                s.inputChars += chars
                pending += chars
                continue
            for _ in range(tools):
                s.add_activity(ts, TOOL)
            s.outputChars += chars
            if usage:
                s.add_event(replace(usage, subagent=own_id != sid) if tmp_dir else usage)
            else:
                s.add_chars(CharEvent(ts, model, pending, chars))
            pending = 0

    parsed = parse_files(ID, chats, _parse_chat)
    # Sessions before their subagents, and the migrated copy (the fuller one) before the old file.
    parsed.sort(key=lambda x: (bool(chats[x[0]][0]), x[0].suffix != ".jsonl", str(x[0])))
    full_ids = {d["id"][:8]: d["id"] for path, d in parsed if not chats[path][0]}
    for path, data in parsed:
        parent, tmp_dir = chats[path]
        sid = full_ids.get(parent[:8], parent) if parent else data["id"]
        add(sid, data["id"], path, tmp_dir, data["start"], data["messages"])

    chat_ids = set(sessions)
    for path, logs in parse_files(f"{ID}-logs", base.glob("tmp/*/logs.json"), _parse_logs):
        for sid, messages in logs.items():
            if sid not in chat_ids:
                add(sid, f"{path}:{sid}", path, path.parent, "", messages)

    for s in sessions.values():
        s.startTime = s.startTime or min((ts for ts, _ in s.activity if ts), default="")
    return list(sessions.values())
