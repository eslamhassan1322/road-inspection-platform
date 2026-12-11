"""Tests for risk alerts.

An alert is only useful if its status means something and its history is intact, so the
tests pin the four statuses, the refusal of a nameless change, and that a resolved
alert stops suppressing new suggestions.
"""

import tempfile
from pathlib import Path

import pytest

from app import database


def _db_with_high_record() -> tuple[Path, int]:
    db = Path(tempfile.mkdtemp()) / "alerts.db"
    database.init_db(db)
    inspection_id = database.save_inspection(
        {
            "source_type": "image",
            "source_name": "a.jpg",
            "location": "Ring Road",
            "severity_level": "High",
            "severity_score": 85.0,
            "priority_score": 106.0,
        },
        [{"class_code": "D40", "confidence": 0.8, "x1": 0.1, "y1": 0.1, "x2": 0.3, "y2": 0.3, "area_ratio": 0.02}],
        db_path=db,
    )
    return db, inspection_id


def test_a_new_alert_starts_pending_and_is_logged():
    db, inspection_id = _db_with_high_record()
    alert_id = database.create_alert(
        database.normalise_location("Ring Road"), "High", "Ring Road", "D40", 106.0,
        source_inspection_id=inspection_id, created_by="Eslam", db_path=db,
    )
    assert database.list_alerts(db_path=db)[0]["status"] == "Pending"
    events = database.alert_events(alert_id, db_path=db)
    assert events[0]["to_status"] == "Pending"
    assert events[0]["changed_by"] == "Eslam"


def test_a_status_change_needs_a_name():
    db, inspection_id = _db_with_high_record()
    alert_id = database.create_alert("ring road", "High", db_path=db)
    with pytest.raises(ValueError):
        database.update_alert_status(alert_id, "Under Review", "   ", db_path=db)


def test_only_the_four_statuses_are_accepted():
    db, inspection_id = _db_with_high_record()
    alert_id = database.create_alert("ring road", "High", db_path=db)
    with pytest.raises(ValueError):
        database.update_alert_status(alert_id, "Ignored", "Eslam", db_path=db)


def test_a_status_change_is_appended_to_the_history():
    db, inspection_id = _db_with_high_record()
    alert_id = database.create_alert("ring road", "High", db_path=db, created_by="Eslam")
    database.update_alert_status(alert_id, "Under Review", "Eslam", "checking", db_path=db)
    database.update_alert_status(alert_id, "Action Required", "Supervisor", "crew sent", db_path=db)
    history = database.alert_events(alert_id, db_path=db)
    assert [(row["from_status"], row["to_status"], row["changed_by"]) for row in history] == [
        (None, "Pending", "Eslam"),
        ("Pending", "Under Review", "Eslam"),
        ("Under Review", "Action Required", "Supervisor"),
    ]
    assert database.alert_counts(db_path=db)["Action Required"] == 1


def test_a_high_record_is_suggested_only_until_an_alert_is_open():
    db, inspection_id = _db_with_high_record()
    assert len(database.alert_candidates(db_path=db)) == 1
    alert_id = database.create_alert("ring road", "High", db_path=db)
    assert database.alert_candidates(db_path=db) == []
    database.update_alert_status(alert_id, "Resolved", "Eslam", db_path=db)
    assert len(database.alert_candidates(db_path=db)) == 1  # resolved, so it can be raised again


def test_a_medium_record_is_not_suggested():
    db = Path(tempfile.mkdtemp()) / "alerts2.db"
    database.init_db(db)
    database.save_inspection(
        {"source_type": "image", "source_name": "b.jpg", "location": "Ring Road",
         "severity_level": "Medium", "severity_score": 55.0},
        [], db_path=db,
    )
    assert database.alert_candidates(db_path=db) == []


def test_candidates_with_a_named_place_come_before_unplaced_ones():
    db = Path(tempfile.mkdtemp()) / "alerts3.db"
    database.init_db(db)
    for location, score in (("", 90.0), ("Ring Road", 70.0)):
        database.save_inspection(
            {"source_type": "image", "source_name": "c.jpg", "location": location,
             "severity_level": "High", "severity_score": score},
            [], db_path=db,
        )
    candidates = database.alert_candidates(db_path=db)
    assert candidates[0]["location"] == "Ring Road"  # named place first, despite lower score
    assert candidates[-1]["location"] in (None, "")
