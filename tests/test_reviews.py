"""Tests for the human review workflow.

The three promises that matter: the model's rows are never overwritten, every decision
leaves an audit row, and nothing unverified reaches a training export.
"""

import sqlite3
import tempfile
from pathlib import Path

import pytest

from app import database


def _db_with_record() -> tuple[Path, int, list[dict]]:
    db = Path(tempfile.mkdtemp()) / "reviews.db"
    database.init_db(db)
    inspection_id = database.save_inspection(
        {
            "source_type": "image",
            "source_name": "a.jpg",
            "location": "Ring Road",
            "severity_level": "Medium",
            "severity_score": 40.0,
        },
        [
            {"class_code": "D40", "confidence": 0.7, "x1": 0.1, "y1": 0.1, "x2": 0.3, "y2": 0.3, "area_ratio": 0.02},
            {"class_code": "D00", "confidence": 0.5, "x1": 0.4, "y1": 0.4, "x2": 0.6, "y2": 0.6, "area_ratio": 0.02},
        ],
        db_path=db,
    )
    record = database.get_inspection(inspection_id, db_path=db)
    return db, inspection_id, record["detections"]


def test_a_correction_does_not_change_the_model_row():
    db, inspection_id, detections = _db_with_record()
    target = detections[0]
    database.review_detection(target["id"], "corrected", "Eslam", class_code="D20", db_path=db)
    stored = database.get_inspection(inspection_id, db_path=db)["detections"][0]
    assert stored["class_code"] == "D40"  # the model's claim is untouched
    assert database.detection_reviews_for(inspection_id, db_path=db)[target["id"]]["class_code"] == "D20"


def test_every_decision_leaves_an_audit_row_with_who_and_when():
    db, inspection_id, detections = _db_with_record()
    database.review_detection(detections[0]["id"], "confirmed", "Eslam", db_path=db)
    database.review_detection(detections[1]["id"], "rejected", "Eslam", note="shadow, not a crack", db_path=db)
    trail = database.reviews_for(inspection_id, db_path=db)
    assert [row["action"] for row in trail] == ["confirm", "reject"]
    assert all(row["reviewer"] == "Eslam" and row["created_at"] for row in trail)
    assert "shadow" in (trail[1]["note"] or "")


def test_only_confirmed_detections_reach_a_training_export():
    db, inspection_id, detections = _db_with_record()
    database.review_detection(detections[0]["id"], "corrected", "Eslam", class_code="D20", db_path=db)
    database.review_detection(detections[1]["id"], "rejected", "Eslam", db_path=db)
    assert database.verified_training_rows(db_path=db) == []
    database.review_detection(detections[0]["id"], "confirmed", "Eslam", db_path=db)
    rows = database.verified_training_rows(db_path=db)
    assert len(rows) == 1
    assert rows[0]["reviewer"] == "Eslam"


def test_a_repair_needs_a_person_and_evidence():
    """A confirmed repair now needs a defect id and a piece of evidence.

    The old call identified the defect by its location text and class, which cannot
    tell two potholes on one street apart, and it accepted a bare note. Both changed
    with the defect register: the defect is named by its own id, and the claim has to
    say how it was verified.
    """
    db, inspection_id, detections = _db_with_record()
    defect = next(row for row in database.open_defects(limit=50, db_path=db) if row["class_code"] == "D40")

    with pytest.raises(ValueError):
        database.confirm_repair(defect["id"], "Eslam", "crew filled it on 12 Dec", "", db_path=db)

    database.confirm_repair(
        defect["id"],
        "Eslam",
        "crew filled it on 12 Dec",
        "photo of the repaired surface, taken 12 Dec",
        db_path=db,
    )

    # The defect leaves the open register...
    assert [row for row in database.open_defects(limit=50, db_path=db) if row["class_code"] == "D40"] == []

    # ...and the claim is attributed to a person in the audit table.
    with sqlite3.connect(db) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT reviewer, action, note FROM reviews WHERE action = 'confirm_repair' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert row is not None
    assert row["reviewer"] == "Eslam"
    assert "crew filled it" in (row["note"] or "")

    # The defect's own history carries the change and the evidence, append-only.
    history = database.defect_history(defect["id"], db_path=db)
    assert [event["to_status"] for event in history][-1] == "Confirmed Repaired"
    assert "photo of the repaired surface" in (history[-1]["evidence"] or "")


def test_rejecting_a_detection_requires_a_real_detection():
    db, inspection_id, detections = _db_with_record()
    with pytest.raises(ValueError):
        database.review_detection(9999, "rejected", "Eslam", db_path=db)


def test_an_invalid_review_status_is_refused():
    db, inspection_id, detections = _db_with_record()
    with pytest.raises(ValueError):
        database.review_detection(detections[0]["id"], "maybe", "Eslam", db_path=db)


def test_approving_a_record_marks_it_reviewed_and_logs_it():
    db, inspection_id, detections = _db_with_record()
    database.approve_record(inspection_id, "Eslam", "checked against the photo", db_path=db)
    assert database.get_inspection(inspection_id, db_path=db)["status"] == "reviewed"
    assert database.reviews_for(inspection_id, db_path=db)[-1]["action"] == "approve_record"
