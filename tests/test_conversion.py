"""Unit tests for the VOC to YOLO conversion.

The expected numbers are worked out by hand in the comments, so the test proves
the arithmetic rather than repeating it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.convert_voc_to_yolo import clip_box, voc_to_yolo_lines  # noqa: E402


def test_centre_box_is_converted_correctly():
    # Image 100x100, box from (25,25) to (75,75).
    # centre = (50,50) -> 0.5, 0.5 ; size = 50 -> 0.5, 0.5
    objects = [{"label": "D40", "xmin": 25, "ymin": 25, "xmax": 75, "ymax": 75}]
    lines, stats = voc_to_yolo_lines(100, 100, objects)
    assert stats == {"written": 1, "dropped": 0, "unknown": 0}
    class_id, cx, cy, w, h = lines[0].split()
    assert class_id == "3"          # D40 is the fourth class
    assert float(cx) == pytest.approx(0.5)
    assert float(cy) == pytest.approx(0.5)
    assert float(w) == pytest.approx(0.5)
    assert float(h) == pytest.approx(0.5)


def test_box_clipped_to_the_image_edge():
    # A box sticking 10 px past the right edge is clamped to the image width.
    assert clip_box(90, 10, 110, 50, 100, 100) == (90.0, 10.0, 100.0, 50.0)


def test_degenerate_box_is_dropped_and_counted():
    objects = [{"label": "D00", "xmin": 50, "ymin": 50, "xmax": 50, "ymax": 80}]
    lines, stats = voc_to_yolo_lines(100, 100, objects)
    assert lines == []
    assert stats["dropped"] == 1


def test_unknown_class_is_reported_not_silently_dropped():
    objects = [{"label": "D43", "xmin": 10, "ymin": 10, "xmax": 40, "ymax": 40}]
    lines, stats = voc_to_yolo_lines(100, 100, objects)
    assert lines == []
    assert stats["unknown"] == 1


def test_alias_label_is_accepted():
    # "d4" is a common typo for D40; it must normalise, not disappear.
    objects = [{"label": "d4", "xmin": 10, "ymin": 10, "xmax": 40, "ymax": 40}]
    lines, stats = voc_to_yolo_lines(100, 100, objects)
    assert stats["written"] == 1
    assert lines[0].startswith("3 ")
