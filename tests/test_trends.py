"""Tests for the historical comparison.

The behaviour that matters most is the wording: a class the latest inspection does not
detect must be reported as "not detected", never as repaired, and a class that appears
for the first time must not be called persisting.
"""

import tempfile
from pathlib import Path

from app import database


def _fresh_db() -> Path:
    path = Path(tempfile.mkdtemp()) / "trends.db"
    database.init_db(path)
    return path


def _save(db: Path, location: str, classes: list[str], severity: float, name: str) -> int:
    return database.save_inspection(
        {
            "source_type": "image",
            "source_name": name,
            "location": location,
            "severity_level": "Medium",
            "severity_score": severity,
        },
        [
            {"class_code": code, "confidence": 0.6, "x1": 0.1, "y1": 0.1, "x2": 0.2, "y2": 0.2, "area_ratio": 0.01}
            for code in classes
        ],
        db_path=db,
    )


def test_history_comes_back_in_time_order_with_its_classes():
    db = _fresh_db()
    _save(db, "Ring Road", ["D00"], 40.0, "one.jpg")
    _save(db, "Ring Road", ["D00", "D40"], 60.0, "two.jpg")
    history = database.road_history(database.normalise_location("Ring Road"), db_path=db)
    assert [item["source_name"] for item in history] == ["one.jpg", "two.jpg"]
    assert history[1]["class_counts"] == {"D00": 1, "D40": 1}


def test_a_new_class_is_new_and_an_old_one_persists():
    db = _fresh_db()
    _save(db, "Ring Road", ["D00"], 40.0, "one.jpg")
    _save(db, "Ring Road", ["D00", "D40"], 60.0, "two.jpg")
    history = database.road_history(database.normalise_location("Ring Road"), db_path=db)
    changes = {item["class_code"]: item["status"] for item in database.class_change(history)}
    assert changes["D00"] == "persisting"
    assert changes["D40"] == "new"


def test_a_class_absent_from_the_latest_is_not_called_repaired():
    db = _fresh_db()
    _save(db, "Ring Road", ["D00", "D40"], 70.0, "one.jpg")
    _save(db, "Ring Road", ["D00"], 50.0, "two.jpg")
    history = database.road_history(database.normalise_location("Ring Road"), db_path=db)
    changes = {item["class_code"]: item["status"] for item in database.class_change(history)}
    assert changes["D40"] == "not detected in the latest inspection"
    assert "repaired" not in changes["D40"].lower()


def test_one_inspection_produces_no_change_rows():
    db = _fresh_db()
    _save(db, "Ring Road", ["D00"], 40.0, "one.jpg")
    history = database.road_history(database.normalise_location("Ring Road"), db_path=db)
    assert database.class_change(history) == []
