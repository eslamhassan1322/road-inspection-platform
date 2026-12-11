"""Unit tests for the road-type priority score.

Priority is deliberately a separate number from severity, so these tests check
the separation as well as the arithmetic.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.severity import ROAD_TYPES, priority  # noqa: E402


def test_each_road_type_has_the_documented_multiplier():
    assert ROAD_TYPES["local"]["multiplier"] == 1.00
    assert ROAD_TYPES["arterial"]["multiplier"] == 1.25
    assert ROAD_TYPES["highway"]["multiplier"] == 1.50


def test_priority_multiplies_severity():
    assert priority(40.0, "local")["priority_score"] == 40.0
    assert priority(40.0, "arterial")["priority_score"] == 50.0
    assert priority(40.0, "highway")["priority_score"] == 60.0


def test_priority_is_capped_at_one_hundred():
    assert priority(90.0, "highway")["priority_score"] == 100.0


def test_an_unknown_road_type_falls_back_to_local_and_says_so():
    result = priority(40.0, "motorway")
    assert result["road_type"] == "local"
    assert result["multiplier"] == 1.0
