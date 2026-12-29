# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Read-only routes for the analysis and sessions views, and the export."""
from __future__ import annotations

from datetime import date
from typing import Any, Literal, Optional  # evaluated by FastAPI on Python 3.9

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse

from . import config as cfg_mod
from . import cost_estimation
from . import insights
from . import providers as providers_pkg
from .cost_api import _lock  # one scan at a time, shared with /api/cost

router = APIRouter()

SOURCE = Query("all", description="Provider id or 'all'")
PROJECT = Query(None, max_length=4096)
FROM = Query(None, alias="from", description="First day, YYYY-MM-DD, local time")
TO = Query(None, alias="to", description="Last day, YYYY-MM-DD, local time")


def _load(source: str) -> tuple[dict[str, Any], list[dict]]:
    if source != "all" and source not in providers_pkg.by_id():
        raise HTTPException(422, "Unknown source.")
    with _lock:
        cfg = cfg_mod.load()
        return cfg, cost_estimation.get_usage_rows(cfg)


def _range(start: str | None, end: str | None) -> tuple[date | None, date | None]:
    try:
        return insights.parse_range(start, end)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/api/insights/analysis")
def api_analysis(
    source: str = SOURCE,
    project: Optional[str] = PROJECT,
    period: Literal["today", "7d", "30d", "month"] = Query("30d"),
    branchProject: Optional[str] = Query(None, max_length=4096, description="Used when 'project' is not set"),
):
    cfg, rows = _load(source)
    return JSONResponse(insights.analysis(rows, cfg, date.today(), period, source,
                                          project or None, branchProject or None))


@router.get("/api/insights/sessions")
def api_sessions(
    source: str = SOURCE,
    project: Optional[str] = PROJECT,
    start: Optional[str] = FROM,
    end: Optional[str] = TO,
    sort: Literal["cost", "date", "tokens"] = Query("date"),
    order: Literal["desc", "asc"] = Query("desc"),
    page: int = Query(1, ge=1, le=1_000_000),
    pageSize: int = Query(25, ge=1, le=200),
):
    first, last = _range(start, end)
    _, rows = _load(source)
    return JSONResponse(insights.list_sessions(
        insights.select(rows, source, project, first, last), rows,
        sort, order == "desc", page, pageSize))


@router.get("/api/insights/session")
def api_session(
    id: str = Query(..., min_length=1, max_length=4096),
    source: str = Query(..., description="Provider id"),
):
    _, rows = _load(source)
    detail = insights.session_detail(rows, source, id)
    if detail is None:
        raise HTTPException(404, "Session not found.")
    return JSONResponse(detail)


@router.get("/api/export")
def api_export(
    format: Literal["csv", "json"] = Query("csv"),
    section: Literal["daily", "models", "projects", "sessions", "rows"] = Query("daily"),
    start: Optional[str] = FROM,
    end: Optional[str] = TO,
    source: str = SOURCE,
    project: Optional[str] = PROJECT,
):
    first, last = _range(start, end)
    _, rows = _load(source)
    rows = insights.select(rows, source, project, first, last)
    if format == "csv":
        body, media = insights.export_csv(rows, section), "text/csv; charset=utf-8"
    else:
        filters = {"from": first and first.isoformat(), "to": last and last.isoformat(),
                   "source": source, "project": insights.without_path(project) if project else None}
        body, media = insights.export_json(rows, section, filters), "application/json"
    name = insights.export_filename(section, format, first, last)
    return StreamingResponse(body, media_type=media,
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})
