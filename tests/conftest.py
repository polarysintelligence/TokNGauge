# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Polarys Intelligence

"""No test may touch the real usage cache of whoever runs the suite."""
import pytest

from backend import disk_cache
from backend.providers import _base


@pytest.fixture(autouse=True)
def private_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKNGAUGE_CACHE_DIR", str(tmp_path / "usage-cache"))
    monkeypatch.setattr(disk_cache, "_paused", False)
    disk_cache._saved_at.clear()
    _base.clear_parse_cache()
    yield
    _base.clear_parse_cache()
