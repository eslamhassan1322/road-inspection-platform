"""Unit tests for the severity rule.

The rule is a documented heuristic, so the tests pin down its behaviour at the
edges: no damage, one confident pothole, and damage that covers a large area.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.inference import Detection  # noqa: E402
from app.severity import LEVELS, assess  # noqa: E402


def make_detection(code, confidence, x1, y1, x2, y2):
    return Detection(class_code=code, class_name=code, confidence=confidence, x1=x1, y1=y1, x2=x2, y2=y2)


def test_no_detections_is_low_with_a_reason():
    result = assess([], 1000, 1000)
    assert result.level == "Low"
    assert result.score == 0.0
    assert result.reasons
    assert result.recommendation


def test_confident_pothole_is_at_least_high():
    # Small box, but a pothole at 90% confidence must not be reported as Low.
    result = assess([make_detection("D40", 0.90, 10, 10, 60, 60)], 1000, 1000)
    assert result.level == "High"


def test_low_confidence_small_crack_can_be_low():
    result = assess([make_detection("D00", 0.30, 10, 10, 30, 30)], 1000, 1000)
    assert result.level in {"Low", "Medium"}


def test_large_damage_area_raises_the_score():
    small = assess([make_detection("D00", 0.60, 0, 0, 50, 50)], 1000, 1000)
    large = assess([make_detection("D00", 0.60, 0, 0, 500, 500)], 1000, 1000)
    assert large.score > small.score
    assert large.area_ratio > small.area_ratio


def test_level_is_always_one_of_the_three_documented_names():
    result = assess([make_detection("D20", 0.8, 0, 0, 400, 400)], 1000, 1000)
    assert result.level in {name for _, name in LEVELS}
    assert 0.0 <= result.score <= 100.0
