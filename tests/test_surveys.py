"""Tests for survey grouping and the summary computed from stored records.

The survey summary is the number a maintenance decision would rest on, so it is
tested against records written by the same save path the app uses, not against
hand-made rows.
"""

import tempfile
from pathlib import Path

from app import database


def _fresh_db() -> Path:
    path = Path(tempfile.mkdtemp()) / "surveys.db"
    database.init_db(path)
    return path


def _save(db: Path, survey_id: int | None, position: int | None, classes: list[tuple[str, float]], severity: str = "Low",
          score: float = 5.0, name: str = "a.jpg") -> int:
    detections = [
        {"class_code": code, "confidence": conf, "x1": 0.1, "y1": 0.1, "x2": 0.2, "y2": 0.2, "area_ratio": 0.01}
        for code, conf in classes
    ]
    return database.save_inspection(
        {
            "source_type": "image",
            "source_name": name,
            "severity_level": severity,
            "severity_score": score,
            "road_type": "local",
            "priority_score": score,
            "survey_id": survey_id,
            "survey_position": position,
        },
        detections,
        db_path=db,
    )


def test_survey_groups_only_its_own_inspections():
    db = _fresh_db()
    survey_id = database.create_survey("Test road", "Giza", "local", None, db_path=db)
    _save(db, survey_id, 1, [("D00", 0.5)], name="one.jpg")
    _save(db, survey_id, 2, [("D40", 0.6)], name="two.jpg")
    _save(db, None, None, [("D10", 0.7)], name="loose.jpg")

    rows = database.survey_inspections(survey_id, db_path=db)
    assert [row["source_name"] for row in rows] == ["one.jpg", "two.jpg"]


def test_summary_counts_come_from_the_stored_rows():
    db = _fresh_db()
    survey_id = database.create_survey("Test road", db_path=db)
    _save(db, survey_id, 1, [("D00", 0.5), ("D00", 0.4)], severity="Medium", score=40.0, name="one.jpg")
    _save(db, survey_id, 2, [("D40", 0.8)], severity="High", score=90.0, name="two.jpg")

    summary = database.survey_summary(survey_id, db_path=db)
    assert summary["images"] == 2
    assert summary["detections"] == 3
    assert {row["class_code"]: row["count"] for row in summary["per_class"]} == {"D00": 2, "D40": 1}
    assert summary["per_severity"] == {"Medium": 1, "High": 1}
    assert summary["worst_severity_score"] == 90.0
    assert summary["worst"]["source_name"] == "two.jpg"


def test_a_survey_needs_a_name():
    db = _fresh_db()
    try:
        database.create_survey("   ", db_path=db)
    except ValueError as exc:
        assert "name" in str(exc)
    else:  # pragma: no cover - would mean the guard disappeared
        raise AssertionError("an unnamed survey was accepted")


def test_listing_surveys_reports_their_size():
    db = _fresh_db()
    survey_id = database.create_survey("Test road", db_path=db)
    _save(db, survey_id, 1, [("D00", 0.5), ("D40", 0.6)])
    listed = database.list_surveys(db_path=db)
    assert listed[0]["inspection_count"] == 1
    assert listed[0]["detection_count"] == 2
