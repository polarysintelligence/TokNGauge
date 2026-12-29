# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""The usage counters saved on disk: same totals, no text, private, removable."""
from __future__ import annotations

import json
import os
import stat

import pytest
from fastapi.testclient import TestClient

from backend import config, cost_estimation as ce, disk_cache, pricing
from backend.providers import _base, claude, codex, copilot_cli, copilot_vscode, cursor, gemini

SECRET = "SECRET-TEXT"


def write(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return path


def reply(n, out=100):
    return {"type": "assistant", "timestamp": f"2026-12-01T10:00:{n:02}Z", "requestId": f"req-{n}",
            "sessionId": "s1", "cwd": "/work/shop", "gitBranch": "main", "uuid": f"u{n}",
            "message": {"id": f"msg-{n}", "model": "claude-opus-5-6", "stop_reason": "end_turn",
                        "content": [{"type": "text", "text": SECRET},
                                    {"type": "tool_use", "id": f"tool-{n}", "input": {"x": SECRET}}],
                        "usage": {"input_tokens": 10, "output_tokens": out, "cache_read_input_tokens": 1000,
                                  "cache_creation": {"ephemeral_1h_input_tokens": 50}}}}


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKNGAUGE_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.setenv("TOKNGAUGE_PRICING", str(tmp_path / "pricing.json"))
    root = tmp_path / "home"
    monkeypatch.setattr(claude, "base_dirs", lambda: [root / "claude"])
    monkeypatch.setattr(codex, "base_dir", lambda: root / "codex")
    monkeypatch.setattr(copilot_cli, "base_dir", lambda: root / "copilot")
    monkeypatch.setattr(copilot_vscode, "vscode_workspace_storage", lambda: root / "vscode")
    monkeypatch.setattr(cursor, "workspace_storage", lambda: root / "cursor")
    monkeypatch.setattr(gemini, "base_dir", lambda: root / "gemini")
    pricing.reload()
    user = {"type": "user", "timestamp": "2026-12-01T09:59:00Z", "uuid": "q1", "sessionId": "s1",
            "cwd": "/work/shop", "message": {"content": SECRET}}
    write(root / "claude/projects/-work-shop/s1.jsonl", [user, reply(1), reply(1), reply(2)])
    write(root / "claude/projects/-work-shop/s2.jsonl", [reply(2), {**reply(3), "sessionId": "s2"}])
    write(root / "codex/sessions/rollout-1.jsonl", [
        {"type": "session_meta", "timestamp": "2026-12-01T10:00:00Z", "payload": {"id": "c1", "cwd": "/work/api"}},
        {"type": "turn_context", "payload": {"model": "gpt-6.2-sol"}},
        {"type": "response_item", "timestamp": "2026-12-01T10:00:01Z",
         "payload": {"role": "user", "content": [{"text": SECRET}]}},
        {"type": "event_msg", "timestamp": "2026-12-01T10:00:02Z", "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": 500, "cached_input_tokens": 400, "output_tokens": 30}}}}])
    write(root / "copilot/p1/events.jsonl", [
        {"type": "session.start", "timestamp": "2026-12-01T10:00:00Z", "data": {"sessionId": "p1"}},
        {"type": "user.message", "timestamp": "2026-12-01T10:00:01Z", "data": {"content": SECRET}},
        {"type": "assistant.message", "timestamp": "2026-12-01T10:00:02Z", "data": {"content": SECRET * 9}}])
    chat = root / "gemini/tmp/shop/chats/session-1.json"
    chat.parent.mkdir(parents=True)
    chat.write_text(json.dumps({"sessionId": "g1", "startTime": "2026-12-01T10:00:00Z", "messages": [
        {"id": "a", "type": "user", "content": SECRET, "timestamp": "2026-12-01T10:00:00Z"},
        {"id": "b", "type": "gemini", "content": SECRET, "model": "gemini-3.1-pro-preview",
         "timestamp": "2026-12-01T10:00:05Z", "tokens": {"input": 100, "output": 20, "cached": 40}}]}))
    yield root
    ce.invalidate_cache()
    pricing._cache = None


def restart():
    _base.clear_parse_cache()
    ce.invalidate_cache()
    disk_cache._saved_at.clear()
    disk_cache._paused = False


def scan():
    ce.invalidate_cache()
    return ce.get_cost_data(), list(ce.get_usage_rows())


def forbid_parsing(monkeypatch):
    def fail(*a, **k):
        raise AssertionError("the log was read again")
    monkeypatch.setattr(claude, "iter_json_lines", fail)
    monkeypatch.setattr(codex, "iter_json_lines", fail)
    monkeypatch.setattr(copilot_cli, "iter_json_lines", fail)
    monkeypatch.setattr(gemini, "_reduce", fail)


def test_same_result_after_restart_without_reading_logs(logs, monkeypatch):
    before = scan()
    assert {r["source"] for r in before[1]} == {"claude", "codex", "copilot-cli", "gemini"}
    restart()
    forbid_parsing(monkeypatch)
    assert scan() == before


def test_files_hold_no_text_paths_or_message_ids(logs):
    scan()
    files = list(disk_cache.directory().iterdir())
    assert len(files) == 4
    text = "".join(p.read_text() for p in files)
    for word in (SECRET, "msg-1", "req-1", "tool-1", str(logs), "rollout-1.jsonl:"):
        assert word not in text


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_only_the_user_can_read_them(logs, monkeypatch, tmp_path):
    monkeypatch.delenv("TOKNGAUGE_CACHE_DIR")
    monkeypatch.setattr(disk_cache.platform, "system", lambda: "Linux")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    old = os.umask(0)
    try:
        scan()
    finally:
        os.umask(old)
    folder = disk_cache.directory()
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert {stat.S_IMODE(p.stat().st_mode) for p in folder.iterdir()} == {0o600}


def test_changed_and_deleted_logs_are_noticed(logs):
    scan()
    restart()
    path = logs / "claude/projects/-work-shop/s2.jsonl"
    write(path, [{**reply(3, out=999), "sessionId": "s2"}])
    changed = scan()
    restart()
    disk_cache.clear()
    restart()
    assert scan() == changed
    path.unlink()
    assert all(r["output"] != 999 for r in scan()[1])


@pytest.mark.parametrize("content", ["", "{", "[]", '{"fingerprint": "old", "files": {}}', "null"])
def test_damaged_or_outdated_file_is_rebuilt(logs, content):
    before = scan()
    for p in disk_cache.directory().iterdir():
        p.write_text(content)
    restart()
    assert scan() == before


def test_damaged_entry_with_a_valid_fingerprint_is_rebuilt(logs):
    before = scan()
    for p in disk_cache.directory().iterdir():
        data = json.loads(p.read_text())
        data["files"] = {k: [v[0], v[1], ["Nope", 1]] for k, v in data["files"].items()}
        p.write_text(json.dumps(data))
    restart()
    assert scan() == before


def test_delete_and_turn_off(logs):
    from server import app
    client = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 5000))
    headers = {"Content-Type": "application/json"}
    scan()
    assert client.get("/api/cache").json()["files"] == 4
    assert client.request("DELETE", "/api/cache", headers=headers).json()["files"] == 0
    write(logs / "claude/projects/-work-shop/s3.jsonl", [{**reply(4), "sessionId": "s3"}])
    scan()
    assert disk_cache.info()["files"] == 0  # not until the next start
    restart()
    scan()
    assert disk_cache.info()["files"] == 4
    config.save({"diskCache": False})
    assert disk_cache.info()["files"] == 0
    restart()
    scan()
    assert disk_cache.info() == {**disk_cache.info(), "enabled": False, "files": 0}


def test_saving_other_settings_keeps_it_deleted(logs):
    scan()
    disk_cache.clear()
    config.save({"diskCache": True, "currency": "EUR"})
    assert disk_cache._paused
