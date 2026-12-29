# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""User configuration (persisted at ``<project_root>/config.json``)."""
from __future__ import annotations

import copy
import json
import math
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "language": "es",
    "currency": "USD",
    "charsPerToken": 4,
    "inputMultiplier": 5,
    "enabledProviders": ["copilot-cli", "copilot-vscode", "cursor", "claude", "codex", "gemini"],
    # FX rates relative to 1 USD. Edit in the Settings panel or here directly
    # if the defaults drift too far from reality.
    "fxRates": {"USD": 1.0, "EUR": 0.92, "GBP": 0.79},
    # Always in USD; 0 means "not set".
    "monthlyBudgetUSD": 0.0,
    "subscriptionMonthlyUSD": 0.0,
    # Keep token counters on this machine for a faster start (backend/disk_cache.py).
    "diskCache": True,
}

MAX_MONTHLY_USD = 1_000_000

VALID_LANGUAGES = {"es", "en"}
VALID_CURRENCIES = {"USD", "EUR", "GBP"}


_LEGACY_PATH = Path.home() / ".tokngauge" / "config.json"


def _project_root() -> Path:
    """Repository root (parent of the ``backend/`` package)."""
    return Path(__file__).resolve().parent.parent


def config_path() -> Path:
    override = os.environ.get("TOKNGAUGE_CONFIG")
    if override:
        return Path(override)
    project_file = _project_root() / "config.json"
    # One-time migration from the legacy ~/.tokngauge/ location so existing
    # users keep their settings without having to re-pick language/currency.
    if not project_file.exists() and _LEGACY_PATH.exists():
        try:
            _write_atomic(project_file, _LEGACY_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return project_file


_INVALID = object()


def _number(value: Any) -> float | None:
    """``value`` as a finite float, or None."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _known_providers() -> set[str]:
    from . import providers
    return set(providers.by_id())


def _clean(key: str, value: Any, current: Any) -> Any:
    """Validated ``value`` for ``key``, or ``_INVALID`` to keep ``current``."""
    if key == "language":
        return value if isinstance(value, str) and value in VALID_LANGUAGES else _INVALID
    if key == "currency":
        return value if isinstance(value, str) and value in VALID_CURRENCIES else _INVALID
    if key == "charsPerToken":
        n = _number(value)
        return _INVALID if n is None else int(max(1, min(20, n)))
    if key == "inputMultiplier":
        n = _number(value)
        return _INVALID if n is None else max(0.0, min(50.0, n))
    if key in ("monthlyBudgetUSD", "subscriptionMonthlyUSD"):
        n = _number(value)
        return _INVALID if n is None or not 0 <= n <= MAX_MONTHLY_USD else n
    if key == "diskCache":
        return value if isinstance(value, bool) else _INVALID
    if key == "enabledProviders":
        if not isinstance(value, list):
            return _INVALID
        known = _known_providers()
        ids = list(dict.fromkeys(x for x in value if isinstance(x, str) and x in known))
        # An empty list is a valid choice; a list with only unknown ids is not.
        return ids if ids or not value else _INVALID
    if key == "fxRates":
        if not isinstance(value, dict):
            return _INVALID
        # Merge, so a partial table keeps the other rates.
        merged = dict(current)
        for ccy, raw in value.items():
            r = _number(raw)
            if ccy in VALID_CURRENCIES and r is not None and 0 < r <= 1000:
                merged[ccy] = r
        merged["USD"] = 1.0  # USD is always the base.
        return merged
    return _INVALID


def _apply(cfg: dict[str, Any], updates: dict[str, Any]) -> None:
    for k, v in updates.items():
        if k in DEFAULTS:
            cleaned = _clean(k, v, cfg[k])
            if cleaned is not _INVALID:
                cfg[k] = cleaned


def load() -> dict[str, Any]:
    """Defaults plus whatever is valid on disk. Never fails on a bad file."""
    cfg = copy.deepcopy(DEFAULTS)
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return cfg
    if isinstance(data, dict):
        _apply(cfg, data)
    return cfg


def _write_atomic(p: Path, text: str) -> None:
    """Replace ``p`` in one step, so a crash never leaves half a file."""
    p = Path(os.path.realpath(p))  # keep a symlinked config a symlink
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if p.exists():
            shutil.copymode(p, tmp)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save(updates: dict[str, Any]) -> dict[str, Any]:
    cfg = load()
    had_cache = cfg["diskCache"]
    _apply(cfg, updates)
    _write_atomic(config_path(), json.dumps(cfg, indent=2, allow_nan=False))
    try:
        from .cost_estimation import invalidate_cache
        invalidate_cache()
    except Exception:
        pass
    if cfg["diskCache"] != had_cache:
        from . import disk_cache
        disk_cache.resume() if cfg["diskCache"] else disk_cache.clear()
    return cfg
