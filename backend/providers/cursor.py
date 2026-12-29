# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Cursor IDE scanner.

Cursor is a VS Code fork that stores chat transcripts under the OS-specific
"User/workspaceStorage" tree, similar to VS Code, but inside its own
`Cursor` application support folder:

* macOS   — `~/Library/Application Support/Cursor/User/workspaceStorage`
* Linux   — `~/.config/Cursor/User/workspaceStorage`
* Windows — `%APPDATA%/Cursor/User/workspaceStorage`

Each workspace dir contains a `workspace.json` (folder URI) and, in some
versions, `anysphere.cursor-chat/transcripts/*.jsonl`. Those transcripts have
no token counts, so their cost is estimated from characters.

What about `state.vscdb`? Current versions keep chats only in SQLite:

* `workspaceStorage/*/state.vscdb`: `ItemTable` has UI state and the index of
  chats (`composer.composerData`).
* `globalStorage/state.vscdb`: `cursorDiskKV` has `composerData:{id}` entries,
  whose `tokenCount` and `usageData` are not filled in reliably. Other versions
  have `bubbleId:*` entries with a `tokenCount`; those have not been checked.

There is no reliable usage to read, so these databases are left alone and such
chats are missing from the totals. The real figures are on Cursor's servers
(dashboard / usage export); reading them needs the user's account, which this
local panel does not touch.
"""
from __future__ import annotations

import json
import os
import platform
from dataclasses import replace
from pathlib import Path

from ._base import (
    TOOL,
    TURN,
    USER,
    CharEvent,
    SessionSummary,
    as_dict,
    as_list,
    home,
    iso_timestamp,
    iter_json_lines,
    normalize_model,
    parse_files,
    project_name_from_path,
)

ID = "cursor"
DISPLAY = "Cursor"


def workspace_storage() -> Path:
    """Locate the OS-specific Cursor workspaceStorage directory."""
    env = os.environ.get("CURSOR_HOME")
    if env:
        return Path(env)
    system = platform.system()
    if system == "Darwin":
        return home() / "Library" / "Application Support" / "Cursor" / "User" / "workspaceStorage"
    if system == "Windows":
        return Path(os.environ.get("APPDATA", "")) / "Cursor" / "User" / "workspaceStorage"
    return home() / ".config" / "Cursor" / "User" / "workspaceStorage"


def is_available() -> bool:
    return workspace_storage().is_dir()


def _workspace_project(ws_dir: Path) -> str:
    try:
        data = as_dict(json.loads((ws_dir / "workspace.json").read_text(encoding="utf-8")))
    except (ValueError, OSError):
        return "unknown"
    return project_name_from_path(str(data.get("folder") or ""))


def _parse_transcript(filepath: Path) -> SessionSummary:
    s = SessionSummary(source=ID, file=filepath.name, sessionId=filepath.stem)
    current_model = "unknown"
    pending_chars = 0
    for event in iter_json_lines(filepath, (b"{",)):
        etype = event.get("type") or event.get("role") or ""
        data = as_dict(event.get("data", event))
        ts = iso_timestamp(data.get("timestamp") or event.get("timestamp"))
        s.startTime = s.startTime or ts
        nm = data.get("model") or event.get("model")
        if nm:
            current_model = normalize_model(str(nm))
        content = data.get("content") or data.get("text") or ""
        if isinstance(content, list):
            content = " ".join(str(p) for p in content)
        chars = len(str(content))
        if etype in ("user", "user.message", "human"):
            s.add_activity(ts, USER)
            s.inputChars += chars
            pending_chars += chars
        elif etype in ("assistant", "assistant.message", "model"):
            s.add_activity(ts, TURN)
            for tr in as_list(data.get("toolRequests")) or as_list(data.get("tools")):
                s.add_activity(ts, TOOL)
                chars += len(str(tr))
            s.outputChars += chars
            s.add_chars(CharEvent(ts, current_model, pending_chars, chars))
            pending_chars = 0
    return s


def scan() -> list[SessionSummary]:
    base = workspace_storage()
    if not base.is_dir():
        return []
    # Possible transcript locations seen in the wild
    files: dict[Path, Path] = {}
    for sub in ("anysphere.cursor-chat/transcripts", "cursor.cursor/transcripts", "transcripts"):
        for path in base.glob(f"*/{sub}/*.jsonl"):
            files[path] = base / path.relative_to(base).parts[0]
    out: list[SessionSummary] = []
    projects: dict[Path, str] = {}
    for path, parsed in parse_files(ID, files, _parse_transcript):
        ws_dir = files[path]
        if ws_dir not in projects:
            projects[ws_dir] = _workspace_project(ws_dir)
        out.append(replace(parsed, cwd=ws_dir.name, project=projects[ws_dir]))
    return out
