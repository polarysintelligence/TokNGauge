# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Shared helpers and types for provider scanners."""
from __future__ import annotations

import json
import logging
import os
import platform
import re
import threading
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import unquote

from .. import disk_cache
from ..models import normalize_model  # noqa: F401 — re-exported for the providers

log = logging.getLogger("tokngauge")

# Kinds used in SessionSummary.activity.
TURN, USER, TOOL = "turn", "user", "tool"


@dataclass
class UsageEvent:
    """Tokens the source itself reported for one model request (or for a slice
    of an aggregate, in which case ``contextTokens`` is None)."""

    timestamp: str
    model: str
    input: int = 0                # NOT cached input
    output: int = 0               # reasoning included
    cacheRead: int = 0
    cacheWrite: int = 0           # 5 minute cache (or no TTL given)
    cacheWriteLong: int = 0       # 1 hour cache
    fast: bool = False
    contextTokens: int | None = None  # whole prompt of this single request
    branch: str = ""
    subagent: bool = False


@dataclass
class CharEvent:
    """One assistant message of a source that reports no usage: its cost is
    estimated from characters. ``outputTokens`` wins over ``outputChars``."""

    timestamp: str
    model: str
    inputChars: int = 0
    outputChars: int = 0
    outputTokens: int = 0


@dataclass
class SessionSummary:
    """A normalized representation of one local agent/IDE session."""

    sessionId: str = ""
    source: str = ""              # provider id (copilot-cli, claude, ...)
    file: str = ""
    startTime: str = ""           # ISO 8601
    lastActivity: str = ""        # ISO 8601
    project: str = "unknown"
    cwd: str = ""
    turns: int = 0
    userMessages: int = 0
    toolCalls: int = 0
    inputChars: int = 0
    outputChars: int = 0
    # When the source reports REAL token usage, populate these:
    measuredInputTokens: int = 0
    measuredOutputTokens: int = 0
    measuredCacheReadTokens: int = 0
    measuredCacheWriteTokens: int = 0
    modelChars: dict[str, int] = field(default_factory=dict)
    modelTokens: dict[str, dict[str, int]] = field(default_factory=dict)
    # Dated detail, used to spread a session over the days it was active.
    events: list[UsageEvent] = field(default_factory=list)
    charEvents: list[CharEvent] = field(default_factory=list)
    activity: list[tuple[str, str]] = field(default_factory=list)  # (timestamp, kind)

    def add_event(self, ev: UsageEvent) -> None:
        """Append a measured event and keep the session totals in step."""
        self.events.append(ev)
        self.measuredInputTokens += ev.input
        self.measuredOutputTokens += ev.output
        self.measuredCacheReadTokens += ev.cacheRead
        self.measuredCacheWriteTokens += ev.cacheWrite + ev.cacheWriteLong
        mt = self.modelTokens.setdefault(ev.model, {
            "input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "cacheWriteLong": 0})
        for k in mt:
            mt[k] += getattr(ev, k)

    def add_chars(self, ev: CharEvent) -> None:
        self.charEvents.append(ev)
        self.modelChars[ev.model] = self.modelChars.get(ev.model, 0) + ev.outputChars

    def add_activity(self, timestamp: str, kind: str) -> None:
        self.activity.append((timestamp, kind))
        if kind == TURN:
            self.turns += 1
        elif kind == USER:
            self.userMessages += 1
        else:
            self.toolCalls += 1

    def to_dict(self) -> dict:
        return asdict(self)


def project_name_from_path(path: str) -> str:
    if not path:
        return "unknown"
    if path.startswith("file://"):
        path = unquote(path[7:])
    parts = path.rstrip("/").rstrip("\\").replace("\\", "/").split("/")
    return parts[-1] if parts and parts[-1] else "unknown"


def safe_load_json(line: str | bytes) -> dict | None:
    """Parse one JSON object; anything else (including a truncated line) is None."""
    try:
        value = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def iter_json_lines(filepath: Path, markers: Iterable[bytes], head: int | None = None,
                    keep: Callable[[bytes], bool] | None = None) -> Iterable[dict]:
    """Yield the JSON objects whose raw line contains one of ``markers``.

    The logs are gigabytes of tool output we do not need, so most lines are
    dropped before parsing them. With ``head`` only the start of the line is
    searched, for formats that put the type first; a line with no "type" there
    is parsed anyway, in case the key order changes. ``keep`` can
    reject more raw lines. (Quotes inside a logged text are escaped, so a marker such as
    ``b'"user"'`` only matches real keys and values.)
    """
    markers = tuple(markers)
    with open(filepath, "rb") as f:
        for line in f:
            part = line if head is None or len(line) <= head else line[:head]
            if not any(m in part for m in markers):
                if head is None or b'"type"' in part:
                    continue
            if keep and not keep(line):
                continue
            entry = safe_load_json(line)
            if entry is not None:
                yield entry


def as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value: Any) -> list:
    return value if isinstance(value, list) else []


def as_int(value: Any) -> int:
    """Non-negative int from a logged counter; 0 for anything unusable."""
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError, OverflowError):
        return 0


def parse_timestamp(value: Any) -> datetime | None:
    """Aware datetime from ISO text or epoch seconds/milliseconds.

    Text without an offset is read as UTC, which is what these tools log.
    """
    if not value or isinstance(value, bool):
        return None
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, timezone.utc)
        text = str(value).strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            # Python 3.9/3.10 only accept 3 or 6 fractional digits.
            dt = datetime.fromisoformat(re.sub(
                r"\.(\d+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), text, count=1))
    except (ValueError, TypeError, OverflowError, OSError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def iso_timestamp(value: Any) -> str:
    """Logged timestamp as text ("" if absent); epochs become ISO 8601."""
    if isinstance(value, str):
        return value
    dt = parse_timestamp(value)
    return dt.isoformat() if dt else ""


# ── Parse cache ───────────────────────────────────────────────────
# Parsed files by provider and path, valid while mtime and size do not change.
# The cached objects are shared: providers must treat them as read-only.
# The first scan starts from the counters saved by `disk_cache`, if any.
_parse_cache: dict[str, dict[str, tuple[tuple[int, int], Any]]] = {}
_unsaved: set[str] = set()  # providers whose counters changed since the last save
_parse_lock = threading.Lock()


def parse_files(provider: str, paths: Iterable[Path], parser: Callable[[Path], Any]) -> list[tuple[Path, Any]]:
    """Run ``parser`` over ``paths``, reusing results of unchanged files.

    A file that cannot be read or parsed is skipped: one bad file must not hide
    the rest. Only counts are logged, never names or content.
    """
    with _parse_lock:
        first = provider not in _parse_cache
        known = dict(_parse_cache.get(provider, {}))
    on_disk = disk_cache.load(provider) if first else {}
    changed = False
    fresh: dict[str, tuple[tuple[int, int], Any]] = {}
    out: list[tuple[Path, Any]] = []
    errors: dict[str, int] = {}
    for path in sorted(set(paths)):
        key = str(path)
        try:
            st = path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
            hit = known.get(key) or (on_disk and on_disk.get(disk_cache.short_id(key)))
            if hit and hit[0] == stamp:
                result = hit[1]
            else:
                result = parser(path)
                changed = True
        except Exception as e:  # noqa: BLE001 — see docstring
            errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1
            continue
        fresh[key] = (stamp, result)
        out.append((path, result))
    with _parse_lock:
        _parse_cache[provider] = fresh  # also forgets deleted files
    if changed or len(fresh) != len(on_disk if first else known):
        _unsaved.add(provider)
    if provider in _unsaved and disk_cache.save(provider, fresh):
        _unsaved.discard(provider)
    if errors:
        log.warning("%s: skipped %d unreadable file(s): %s", provider, sum(errors.values()),
                    ", ".join(f"{k} x{v}" for k, v in sorted(errors.items())))
    return out


def clear_parse_cache() -> None:
    with _parse_lock:
        _parse_cache.clear()
        _unsaved.clear()


def home() -> Path:
    return Path.home()


def vscode_workspace_storage() -> Path:
    system = platform.system()
    if system == "Darwin":
        return home() / "Library" / "Application Support" / "Code" / "User" / "workspaceStorage"
    if system == "Windows":
        return Path(os.environ.get("APPDATA", "")) / "Code" / "User" / "workspaceStorage"
    return home() / ".config" / "Code" / "User" / "workspaceStorage"
