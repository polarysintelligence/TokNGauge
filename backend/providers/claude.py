# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Claude Code scanner — `~/.claude/projects/{slug}/**/*.jsonl`.

* `{slug}/{session}.jsonl` is a session;
  `{slug}/{session}/subagents/**/agent-*.jsonl` are its subagents, whose usage
  belongs to that session.
* One API response is logged as several `assistant` lines (one per content
  block) that repeat the same `message.usage`, and resumed or copied sessions
  repeat whole messages in other files. A response is therefore identified by
  (`message.id`, `requestId`) across ALL files and counted once.
* Requests Claude Code makes on the side (titles, some compactions) are not
  written to these files, so its own `/cost` can be slightly higher.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from ..disk_cache import short_id
from ._base import (
    TOOL,
    TURN,
    USER,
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

ID = "claude"
DISPLAY = "Claude CLI"
SYNTHETIC = "synthetic"  # messages Claude Code writes itself: no request, no cost


def base_dirs() -> list[Path]:
    dirs: list[Path] = []
    env_many = os.environ.get("CLAUDE_CONFIG_DIRS")
    if env_many:
        dirs.extend(Path(p) for p in env_many.split(os.pathsep) if p)
    env_one = os.environ.get("CLAUDE_CONFIG_DIR")
    if env_one:
        dirs.append(Path(env_one))
    if not dirs:
        dirs.append(home() / ".claude")
    return dirs


def is_available() -> bool:
    return any(d.is_dir() for d in base_dirs())


def _unslug(name: str) -> str:
    # Claude encodes the project path as e.g. "-Users-foo-projects-bar". The
    # real dashes are lost, so this is only used when no line has a `cwd`.
    if name.startswith("-"):
        return "/" + name[1:].replace("-", "/")
    return name


def _slug(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", path)


class _Message:
    """One API response, merged from all the lines that repeat it."""

    __slots__ = ("timestamp", "model", "tokens", "fast", "tools", "rank", "branch", "sidechain")

    def __init__(self, timestamp: str, model: str, tokens: tuple, fast: bool, tools: set, rank: tuple,
                 branch: str, sidechain: bool):
        self.timestamp = timestamp
        self.model = model
        self.tokens = tokens  # input, output, cache read, cache write 5m, cache write 1h
        self.fast = fast
        self.tools = tools
        self.rank = rank      # how complete the usage is; the highest one wins
        self.branch = branch
        self.sidechain = sidechain


def _merge(a: _Message, b: _Message) -> _Message:
    """Final usage of the two, earliest timestamp, union of the tool calls."""
    best = b if b.rank >= a.rank else a
    stamps = [t for t in (a.timestamp, b.timestamp) if t]
    return _Message(min(stamps) if stamps else "", best.model, best.tokens, best.fast,
                    a.tools | b.tools, best.rank, a.branch or b.branch, a.sidechain or b.sidechain)


def _read_message(entry: dict, fallback_id: str) -> tuple[str, _Message] | None:
    msg = as_dict(entry.get("message"))
    model = str(msg.get("model") or "")
    if model.strip("<>") == SYNTHETIC:
        return None
    mid = msg.get("id")
    key = short_id(mid, entry.get("requestId") or "") if mid else short_id(fallback_id)
    usage = as_dict(msg.get("usage"))
    created = as_dict(usage.get("cache_creation"))
    long = as_int(created.get("ephemeral_1h_input_tokens"))
    short = max(as_int(created.get("ephemeral_5m_input_tokens")),
                as_int(usage.get("cache_creation_input_tokens")) - long)
    tokens = (as_int(usage.get("input_tokens")), as_int(usage.get("output_tokens")),
              as_int(usage.get("cache_read_input_tokens")), short, long)
    tools = {short_id(b.get("id") or f"{key}#{i}")
             for i, b in enumerate(as_list(msg.get("content")))
             if isinstance(b, dict) and b.get("type") == "tool_use"}
    rank = (tokens[1], msg.get("stop_reason") is not None, sum(tokens))
    return key, _Message(iso_timestamp(entry.get("timestamp")), normalize_model(model), tokens,
                         usage.get("speed") == "fast", tools, rank,
                         str(entry.get("gitBranch") or ""), bool(entry.get("isSidechain")))


def _is_prompt(entry: dict) -> bool:
    """True for something a person sent: not tool results, nor injected text."""
    if entry.get("isMeta") or entry.get("isSidechain") or entry.get("isCompactSummary"):
        return False
    content = as_dict(entry.get("message")).get("content")
    if isinstance(content, list):
        return not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)
    return bool(content)


def _worth_parsing(line: bytes) -> bool:
    # Tool results are most of the volume and carry nothing we count.
    return b'"assistant"' in line or b'"tool_result"' not in line


def _parse_jsonl(filepath: Path) -> dict[str, Any]:
    messages: dict[str, _Message] = {}
    prompts: dict[str, tuple[str, int]] = {}
    cwds: list[str] = []
    session_ids: set[str] = set()
    stamps: list[str] = []
    for n, entry in enumerate(iter_json_lines(filepath, (b'"assistant"', b'"user"'),
                                               keep=_worth_parsing)):
        etype = entry.get("type")
        if etype not in ("assistant", "user"):
            continue
        ts = iso_timestamp(entry.get("timestamp"))
        if ts:
            stamps.append(ts)
        cwd = entry.get("cwd")
        if isinstance(cwd, str) and cwd and cwd not in cwds:
            cwds.append(cwd)
        if entry.get("sessionId"):
            session_ids.add(str(entry["sessionId"]))
        fallback_id = f"{filepath}:{n}"
        if etype == "assistant":
            read = _read_message(entry, fallback_id)
            if read:
                key, msg = read
                messages[key] = _merge(messages[key], msg) if key in messages else msg
        elif _is_prompt(entry):
            content = as_dict(entry.get("message")).get("content")
            prompts[short_id(entry.get("uuid") or fallback_id)] = (
                ts, len(content if isinstance(content, str) else str(content)))
    return {
        "messages": messages, "prompts": prompts, "cwds": cwds, "sessionIds": session_ids,
        "first": min(stamps, default=""), "last": max(stamps, default=""),
    }


def _log_files() -> dict[Path, tuple[str, str]]:
    """Every log file → (project slug, session id)."""
    files: dict[Path, tuple[str, str]] = {}
    for base in {d.resolve() for d in base_dirs()}:
        projects = base / "projects"
        if not projects.is_dir():
            continue
        for path in projects.rglob("*.jsonl"):
            parts = path.relative_to(projects).parts
            if len(parts) >= 2 and path.is_file():
                files[path] = (parts[0], path.stem if len(parts) == 2 else parts[1])
    return files


def scan() -> list[SessionSummary]:
    files = _log_files()
    parsed = parse_files(ID, files, _parse_jsonl)

    # A repeated message goes to the file most likely to be the original: one
    # that does not carry another session's id, then the one that started and
    # ended first. The path makes the choice the same on every scan.
    def originality(item: tuple[Path, dict]) -> tuple:
        path, data = item
        foreign = bool(data["sessionIds"] - {files[path][1]})
        return (foreign, data["first"], data["last"], str(path))

    parsed.sort(key=originality)

    merged: dict[tuple, _Message] = {}
    owner: dict[tuple, tuple[str, str]] = {}
    from_subagent: set[tuple] = set()
    sessions: dict[tuple[str, str], SessionSummary] = {}
    cwds: dict[tuple[str, str], list[str]] = {}
    seen_prompts: set[str] = set()
    for path, data in parsed:
        where = files[path]
        nested = path.parent.name != where[0]
        s = sessions.get(where)
        if s is None:
            s = sessions[where] = SessionSummary(source=ID, sessionId=where[1], file=path.name)
        if not nested:
            s.file = path.name
        # The session's own directories go before those of its subagents.
        known = cwds.setdefault(where, [])
        known[:] = known + data["cwds"] if nested else data["cwds"] + known
        for key, msg in data["messages"].items():
            if key in merged:
                merged[key] = _merge(merged[key], msg)
            else:
                merged[key] = msg
                if nested:
                    from_subagent.add(key)
                owner[key] = where
        for uid, (ts, chars) in data["prompts"].items():
            if uid not in seen_prompts:
                seen_prompts.add(uid)
                s.add_activity(ts, USER)
                s.inputChars += chars

    seen_tools: set[str] = set()
    for key, msg in merged.items():
        s = sessions[owner[key]]
        inp, out, read, short, long = msg.tokens
        s.add_activity(msg.timestamp, TURN)
        s.add_event(UsageEvent(msg.timestamp, msg.model, inp, out, read, short, long,
                               msg.fast, inp + read + short + long, msg.branch,
                               msg.sidechain or key in from_subagent))
        for tool in msg.tools - seen_tools:
            s.add_activity(msg.timestamp, TOOL)
        seen_tools |= msg.tools

    out_sessions: list[SessionSummary] = []
    for where, s in sessions.items():
        if not s.activity:
            continue  # no conversation, or only a copy of another session
        paths = cwds[where]
        # Sessions can `cd` around: prefer the directory the project is named after.
        s.cwd = next((c for c in paths if _slug(c) == where[0]),
                     paths[0] if paths else _unslug(where[0]))
        s.project = project_name_from_path(s.cwd)
        s.startTime = min((ts for ts, _ in s.activity if ts), default="")
        out_sessions.append(s)
    return out_sessions
