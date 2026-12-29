# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""API routes.

Handlers are plain ``def`` on purpose: they read many files, so FastAPI runs
them in its thread pool and the server stays responsive meanwhile.
"""
from __future__ import annotations

import math
import threading
from typing import Any, Dict, Literal, Optional  # evaluated by FastAPI on Python 3.9

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import JSONResponse

from . import config as cfg_mod
from . import disk_cache
from . import pricing as pricing_mod
from . import providers as providers_pkg
from .cost_estimation import get_cost_data, get_projects_list, invalidate_cache

router = APIRouter()

MAX_DAYS = 3660

# One scan at a time: a second request waits and then reuses the cached scan.
# Writes take it too, so a scan never mixes old and new settings.
_lock = threading.Lock()


def _require_finite(value: Any) -> None:
    """Refuse NaN and infinities, which Python's JSON parser lets through."""
    if isinstance(value, dict):
        for v in value.values():
            _require_finite(v)
    elif isinstance(value, list):
        for v in value:
            _require_finite(v)
    elif isinstance(value, (int, float, str)):
        try:
            finite = math.isfinite(float(value))
        except OverflowError:
            finite = False
        except ValueError:
            return  # ordinary text
        if not finite:
            raise HTTPException(422, "Numbers must be finite.")


def _write(action: Any, *args: Any) -> JSONResponse:
    with _lock:
        try:
            return JSONResponse(action(*args))
        except OSError as e:
            raise HTTPException(500, f"Could not write the file: {e.strerror or 'I/O error'}") from e


@router.get("/api/cost")
def api_cost(
    source: str = Query("all", description="Provider id or 'all'"),
    project: Optional[str] = Query(None, max_length=4096),
    period: Literal["daily", "monthly", "yearly"] = Query("daily"),
    days: Optional[int] = Query(None, ge=1, le=MAX_DAYS),
    refresh: int = Query(0, description="Set to 1 to bypass cache"),
):
    if source != "all" and source not in providers_pkg.by_id():
        raise HTTPException(422, "Unknown source.")
    with _lock:
        if refresh:
            invalidate_cache()
        return JSONResponse(get_cost_data(source=source, project=project, period=period, days=days))


@router.get("/api/cost/projects")
def api_projects():
    with _lock:
        return JSONResponse(get_projects_list())


@router.get("/api/providers")
def api_providers():
    return JSONResponse(providers_pkg.info())


@router.get("/api/config")
def api_get_config():
    return JSONResponse(cfg_mod.load())


@router.post("/api/config")
def api_save_config(payload: Dict[str, Any] = Body(...)):
    _require_finite(payload)
    return _write(cfg_mod.save, payload)


@router.get("/api/cache")
def api_cache():
    """Where the saved usage counters are and how much they take."""
    return JSONResponse(disk_cache.info())


@router.delete("/api/cache")
def api_clear_cache():
    """Delete the saved usage counters (not the logs)."""
    return _write(disk_cache.clear)


@router.get("/api/pricing")
def api_get_pricing():
    """Return defaults, user overrides, effective merged pricing and file path."""
    return JSONResponse(pricing_mod.snapshot())


@router.post("/api/pricing")
def api_save_pricing(payload: Dict[str, Any] = Body(...)):
    """Merge ``payload`` into the user pricing overrides file and reload."""
    _require_finite(payload)
    return _write(pricing_mod.save, payload)


def _reload_pricing() -> dict[str, Any]:
    pricing_mod.reload()
    return pricing_mod.snapshot()


@router.post("/api/pricing/reload")
def api_reload_pricing():
    """Re-read overrides from disk and bust cost caches."""
    return _write(_reload_pricing)


@router.delete("/api/pricing")
def api_reset_pricing():
    """Remove user overrides and restore defaults."""
    return _write(pricing_mod.reset)
