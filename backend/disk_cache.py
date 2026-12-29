# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Usage counters kept on disk so that starting up does not re-read every log.

* **What**: for each log file, the token totals of every response with its
  date, model and git branch, plus message lengths, session ids and the project
  folder. Never prompts, answers, tool output or titles. Log paths and message
  ids are stored hashed.
* **Where**: the per-user cache directory of the system, never the project
  folder, which may be inside a synced one. Nothing is sent anywhere.
* **Who**: the directory is 0700 and the files 0600. (On Windows the user's
  LocalAppData permissions apply.)
* **Off switch**: ``diskCache`` in the settings, which also deletes the files.
  ``TOKNGAUGE_CACHE_DIR`` moves the directory.

It is only a cache: a missing, damaged or outdated file is ignored and rebuilt.
The format is JSON, so loading it can never run code.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

log = logging.getLogger("tokngauge")

FORMAT = 1
SAVE_EVERY_SECONDS = 300  # logs in use change all the time
_PREFIX, _SUFFIX = "usage-", ".json"

_lock = threading.Lock()
_saved_at: dict[str, float] = {}
_paused = False  # after a manual delete, until the next start


def directory() -> Path:
    override = os.environ.get("TOKNGAUGE_CACHE_DIR")
    if override:
        return Path(override)
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Caches" / "TokNGauge"
    if system == "Windows":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "TokNGauge" / "Cache"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "tokngauge"


def enabled() -> bool:
    from . import config
    return bool(config.load()["diskCache"])


def short_id(*parts: Any) -> str:
    """Stable hash of an identifier: enough to compare, useless to read."""
    return hashlib.blake2b("\0".join(map(str, parts)).encode("utf-8", "replace"), digest_size=12).hexdigest()


def _fingerprint() -> str:
    """Changes with the code that reads the logs, so old results are dropped."""
    h = hashlib.blake2b(str(FORMAT).encode(), digest_size=12)
    here = Path(__file__).resolve().parent
    for p in [here / "models.py", *sorted((here / "providers").glob("*.py"))]:
        try:
            h.update(p.read_bytes())
        except OSError:
            pass
    return h.hexdigest()


# ── JSON codec for what the parsers return ────────────────────────
# Containers become [tag, ...] because JSON has no tuples, sets or free keys.


def _types() -> dict[str, tuple[type, tuple[str, ...]]]:
    from dataclasses import fields
    from .providers import claude
    from .providers._base import CharEvent, SessionSummary, UsageEvent
    out = {c.__name__: (c, tuple(f.name for f in fields(c))) for c in (UsageEvent, CharEvent, SessionSummary)}
    out["Message"] = (claude._Message, claude._Message.__slots__)
    return out


def _encoder() -> Any:
    names = {cls: (tag, fields) for tag, (cls, fields) in _types().items()}

    def enc(o: Any) -> Any:
        if o is None or isinstance(o, (str, int, float)):
            return o
        if isinstance(o, dict):
            return ["d", *(x for k, v in o.items() for x in (enc(k), enc(v)))]
        for kind, tag in ((list, "l"), (tuple, "t"), (set, "s")):
            if isinstance(o, kind):
                return [tag, *map(enc, o)]
        tag, fields = names[type(o)]
        return [tag, *(enc(getattr(o, f)) for f in fields)]
    return enc


def _decoder() -> Any:
    types = {tag: cls for tag, (cls, _) in _types().items()}

    def dec(o: Any) -> Any:
        if not isinstance(o, list):
            return o
        tag = o[0]
        items = [dec(x) if isinstance(x, list) else x for x in o[1:]]
        if tag == "t":
            return tuple(items)
        if tag == "l":
            return items
        if tag == "d":
            return dict(zip(items[::2], items[1::2]))
        if tag == "s":
            return set(items)
        return types[tag](*items)
    return dec


# ── Load, save, delete ────────────────────────────────────────────


def _path(provider: str) -> Path:
    return directory() / f"{_PREFIX}{provider}{_SUFFIX}"


def load(provider: str) -> dict[str, tuple[tuple[int, int], Any]]:
    """{hashed log path: ((mtime, size), parsed result)}; empty if unusable."""
    if not enabled():
        return {}
    try:
        data = json.loads(_path(provider).read_text(encoding="utf-8"))
        if data["fingerprint"] != _fingerprint():
            return {}
        dec = _decoder()
        return {k: ((m, s), dec(v)) for k, (m, s, v) in data["files"].items()}
    except FileNotFoundError:
        return {}
    except Exception as e:  # noqa: BLE001 — a bad cache must never matter
        log.warning("%s: ignoring unusable usage cache (%s)", provider, type(e).__name__)
        return {}


def save(provider: str, files: dict[str, tuple[tuple[int, int], Any]]) -> bool:
    """Write the counters. Returns False if it was not (yet) needed or possible."""
    with _lock:
        last = _saved_at.get(provider)
        if _paused or not files or (last is not None and time.monotonic() - last < SAVE_EVERY_SECONDS):
            return False
        if not enabled():
            return False
        tmp = ""
        try:
            enc = _encoder()
            text = json.dumps({"fingerprint": _fingerprint(),
                               "files": {short_id(k): [*stamp, enc(v)] for k, (stamp, v) in files.items()}},
                              separators=(",", ":"))
            folder = directory()
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            if not os.environ.get("TOKNGAUGE_CACHE_DIR"):
                os.chmod(folder, 0o700)
            fd, tmp = tempfile.mkstemp(dir=str(folder), prefix=".usage-", suffix=".tmp")  # created 0600
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, _path(provider))
        except Exception as e:  # noqa: BLE001 — read-only disk, full disk...
            log.warning("%s: could not write the usage cache (%s)", provider, type(e).__name__)
            if tmp:
                Path(tmp).unlink(missing_ok=True)
            _saved_at[provider] = time.monotonic()  # do not retry on every scan
            return False
        _saved_at[provider] = time.monotonic()
        return True


def _files() -> list[Path]:
    folder = directory()
    return [*folder.glob(f"{_PREFIX}*{_SUFFIX}"), *folder.glob(".usage-*.tmp")]


def info() -> dict[str, Any]:
    files = _files()
    return {"enabled": enabled(), "path": str(directory()), "files": len(files),
            "bytes": sum(p.stat().st_size for p in files)}


def resume() -> None:
    """The user has just asked for the cache: allow writing again."""
    global _paused
    _paused = False


def clear() -> dict[str, Any]:
    """Delete the files. They are not written again until the next start."""
    global _paused
    with _lock:
        _paused = True
        _saved_at.clear()
        for p in _files():
            p.unlink(missing_ok=True)
        try:
            directory().rmdir()  # only if nothing else is in it
        except OSError:
            pass
    return info()
