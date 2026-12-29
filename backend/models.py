# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""Canonical model ids.

:func:`normalize_model` turns the many spellings found in the logs of each
assistant into one id per model *version*::

    us.anthropic.claude-opus-4-5-20251101-v1:0  ->  claude-opus-4-5
    claude-opus-5.6 / claude-opus-5-6[1m]       ->  claude-opus-5-6
    claude-3-5-sonnet-20241022                  ->  claude-sonnet-3-5
    openai/gpt-5.6-sol                          ->  gpt-5.6-sol
    models/gemini-3.1-pro-preview               ->  gemini-3.1-pro

It works on patterns (family + version), not on a list of known models: a model
released tomorrow keeps its own id, so it can never inherit another one's price.

Two things are deliberately kept in the id because they change the price: an
unrecognised variant (``gpt-5.4-mini``, ``gpt-5.1-codex-max``) and a trailing
``-fast``, which ``pricing.event_cost`` understands.
"""
from __future__ import annotations

import re
from functools import lru_cache

UNKNOWN = "unknown"
MAX_MODEL_NAME = 80

_CLAUDE_FAMILIES = r"(?:opus|sonnet|haiku|fable|mythos)"

# 20250514, 2025-05-14; preceded by "-" or, on Vertex, "@".
_DATE = re.compile(r"[-@]20\d{2}(?:\d{4}|-\d{2}-\d{2})(?=$|[-:@])")
# Gemini previews: -preview, -exp, -preview-05-06, -preview-09-2025.
_PREVIEW = re.compile(r"-(?:preview|exp)(?:-\d{2}-(?:\d{4}|\d{2}))?(?=$|-)")
_EFFORT = re.compile(r"-(?:none|minimal|low|medium|high|xhigh)$")
_CLAUDE_EFFORT = re.compile(r"-(?:thinking|minimal|low|medium|high|xhigh|max|1m)$")

_VERSION = r"(\d{1,2})(?:[-.](\d{1,2}))?(?=$|-)"
_CLAUDE_FAMILY_FIRST = re.compile(r"^claude-([a-z]+)-" + _VERSION + r"(.*)$")
_CLAUDE_VERSION_FIRST = re.compile(r"^claude-" + _VERSION + r"-([a-z]+)(.*)$")


def _strip_all(pattern: re.Pattern[str], name: str) -> str:
    """Remove ``pattern`` repeatedly (suffixes can be stacked)."""
    while True:
        shorter = pattern.sub("", name)
        if shorter == name:
            return name
        name = shorter


def _strip_release_tag(name: str) -> str:
    """Drop ``-latest`` / ``-preview``, unless that leaves no version at all
    (``chat-latest`` is a model of its own, not "chat")."""
    shorter = re.sub(r"-latest$", "", _PREVIEW.sub("", name))
    return shorter if re.search(r"\d", shorter) else name


def _claude(name: str) -> str:
    name = re.sub(r"-v\d+(?::\d+)?$", "", name)  # Bedrock revision
    name = re.sub(r"[:@](?:beta|thinking|default)$", "", name)
    name = _strip_all(_CLAUDE_EFFORT, _strip_release_tag(name))
    m = _CLAUDE_FAMILY_FIRST.match(name)
    if m:
        family, major, minor, rest = m.groups()
    else:
        m = _CLAUDE_VERSION_FIRST.match(name)
        if not m:
            return name.replace(".", "-")
        major, minor, family, rest = m.groups()
    # "claude-opus-4-0" is an official alias of "claude-opus-4".
    version = major if minor is None or int(minor) == 0 else f"{major}-{minor}"
    return f"claude-{family}-{version}{rest}"


def _gpt(name: str) -> str:
    name = re.sub(r"^gpt(?=\d)", "gpt-", name)
    name = re.sub(r"-(?:0[1-9]|1[0-2])[0-3]\d$", "", name)  # gpt-4-0613
    name = re.sub(r"^gpt-(\d{1,2})-(\d{1,2})(?=$|-)", r"gpt-\1.\2", name)
    return _strip_all(_EFFORT, _strip_release_tag(name))


def _gemini(name: str) -> str:
    name = re.sub(r"-customtools$", "", name)
    name = _strip_release_tag(name)
    name = re.sub(r"-00\d$", "", name)  # stable revision: gemini-2.0-flash-001
    name = re.sub(r"^gemini-(\d{1,2})-(\d{1,2})(?=$|-)", r"gemini-\1.\2", name)
    return _strip_all(_EFFORT, name)


@lru_cache(maxsize=2048)
def _normalize(raw: str) -> str:
    # The slice bounds the work on garbage input.
    name = raw[:400].strip().lower()
    name = re.sub(r"\s*[\[(][^\])]*[\])]\s*$", "", name)  # "[1m]", "(Preview)"
    name = name.rstrip("/").rsplit("/", 1)[-1]  # provider/…, models/…, ARNs
    name = re.sub(r"^(?:[a-z-]+\.)?anthropic\.", "", name)  # Bedrock regions
    name = re.sub(r"[\s_]+", "-", name)
    name = re.sub(r"[^\w.:@+-]", "", name).strip("-.:@")
    if not name:
        return UNKNOWN

    if re.match(_CLAUDE_FAMILIES + r"-\d", name):
        name = "claude-" + name
    is_claude = name.startswith("claude-")
    is_gpt = re.match(r"(?:gpt-?|o)\d", name)
    is_gemini = name.startswith("gemini-")
    if is_claude or is_gpt or is_gemini:
        name = _DATE.sub("", name)
        fast = name.endswith("-fast")
        if fast:
            name = name[: -len("-fast")]
        name = (_claude if is_claude else _gemini if is_gemini else _gpt)(name)
        if fast:
            name += "-fast"
    return name[:MAX_MODEL_NAME] or UNKNOWN


def normalize_model(raw: str) -> str:
    """Canonical id for ``raw``; its clean lowercase name when the family is
    not recognised; ``"unknown"`` when empty."""
    if not isinstance(raw, str):
        return UNKNOWN
    return _normalize(raw)
