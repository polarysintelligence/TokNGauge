# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""VS Code Copilot Chat transcript scanner.

The transcripts have no token counts and usually do not name the model, so the
cost is estimated from characters.
"""
from __future__ import annotations

import json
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
    iso_timestamp,
    iter_json_lines,
    normalize_model,
    parse_files,
    project_name_from_path,
    vscode_workspace_storage,
)

ID = "copilot-vscode"
DISPLAY = "Copilot VS Code"


def is_available() -> bool:
    return vscode_workspace_storage().is_dir()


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
    for event in iter_json_lines(filepath, (b'"session.', b'"user.message"', b'"assistant.message"')):
        etype = event.get("type", "")
        data = as_dict(event.get("data", event))
        ts = iso_timestamp(event.get("timestamp") or data.get("timestamp"))
        if etype == "session.start":
            s.sessionId = str(data.get("sessionId") or s.sessionId)
            s.startTime = iso_timestamp(data.get("startTime")) or ts
        elif etype == "session.model_change":
            nm = data.get("newModel") or data.get("model")
            if nm:
                current_model = normalize_model(str(nm))
        elif etype == "user.message":
            s.add_activity(ts, USER)
            chars = len(str(data.get("content") or ""))
            s.inputChars += chars
            pending_chars += chars
        elif etype == "assistant.message":
            s.add_activity(ts, TURN)
            chars = len(str(data.get("content") or ""))
            for tr in as_list(data.get("toolRequests")):
                s.add_activity(ts, TOOL)
                chars += len(str(as_dict(tr).get("arguments", "")))
            s.outputChars += chars
            s.add_chars(CharEvent(ts, current_model, pending_chars, chars))
            pending_chars = 0
    return s


def scan() -> list[SessionSummary]:
    base = vscode_workspace_storage()
    if not base.is_dir():
        return []
    out: list[SessionSummary] = []
    projects: dict[Path, str] = {}
    for path, parsed in parse_files(ID, base.glob("*/GitHub.copilot-chat/transcripts/*.jsonl"),
                                    _parse_transcript):
        ws_dir = path.parents[2]
        if ws_dir not in projects:
            projects[ws_dir] = _workspace_project(ws_dir)
        out.append(replace(parsed, cwd=ws_dir.name, project=projects[ws_dir]))
    return out
