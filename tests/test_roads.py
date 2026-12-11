"""Tests for roads and segments.

The reason roads exist is that a typed location is a fragile identity. These tests pin
that behaviour: two spellings are one road, a segment needs a label, and an inspection
attached to a segment shows up in that segment's history.
"""

import tempfile
from pathlib import Path

import pytest

from app import database


def _db() -> Path:
    path = Path(tempfile.mkdtemp()) / "roads.db"
    database.init_db(path)
    return path


def test_two_spellings_of_one_road_are_one_road():
    db = _db()
    first = database.create_road("Ring Road", db_path=db)
    second = database.create_road("  ring   road ", db_path=db)
    assert first == second
    assert len(database.list_roads(db_path=db)) == 1


def test_a_road_needs_a_name():
    db = _db()
    with pytest.raises(ValueError):
        database.create_road("   ", db_path=db)


def test_a_segment_needs_a_label():
    db = _db()
    road_id = database.create_road("Ring Road", db_path=db)
    with pytest.raises(ValueError):
        database.create_segment(road_id, "  ", db_path=db)


def test_segment_coordinates_are_optional_and_kept_when_given():
    db = _db()
    road_id = database.create_road("Ring Road", db_path=db)
    database.create_segment(road_id, "Northbound 1", db_path=db)
    database.create_segment(road_id, "Northbound 2", (30.1, 31.2), (30.11, 31.21), db_path=db)
    segments = {segment["label"]: segment for segment in database.list_segments(road_id, db_path=db)}
    assert segments["Northbound 1"]["start_lat"] is None
    assert segments["Northbound 2"]["start_lat"] == 30.1


def test_an_inspection_attached_to_a_segment_appears_in_its_history():
    db = _db()
    road_id = database.create_road("Ring Road", db_path=db)
    segment_id = database.create_segment(road_id, "Northbound 1", db_path=db)
    database.save_inspection(
        {
            "source_type": "image",
            "source_name": "a.jpg",
            "severity_level": "Medium",
            "severity_score": 40.0,
            "segment_id": segment_id,
        },
        [{"class_code": "D00", "confidence": 0.6, "x1": 0.1, "y1": 0.1, "x2": 0.2, "y2": 0.2, "area_ratio": 0.01}],
        db_path=db,
    )
    history = database.segment_history(segment_id, db_path=db)
    assert len(history) == 1
    assert history[0]["class_counts"] == {"D00": 1}
    assert database.list_segments(road_id, db_path=db)[0]["inspections"] == 1
